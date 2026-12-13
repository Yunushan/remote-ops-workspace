"""Exercise release and health checks against real HTTPError response streams."""
from __future__ import annotations

import io
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import check_mobile_emulator_smoke as mobile
from scripts import check_preview_redistribution as preview
from scripts import check_published_release_notes as notes
from scripts import check_release_remote_preconditions as preconditions
from scripts import check_repository_governance as governance
from scripts import native_installer_recovery as native
from scripts import release_candidate_inventory as inventory
from scripts import run_web_recovery_drill as drill


@pytest.mark.parametrize("client", ["preconditions", "inventory"])
@pytest.mark.parametrize("interrupted", [False, True])
def test_github_error_detail_is_bounded_and_always_closed(monkeypatch, client, interrupted):
    url = "https://api.github.com/repos/example/project/releases"

    class Body(io.BytesIO):
        def read(self, size=-1):
            assert size == 2000
            if interrupted:
                raise TimeoutError("interrupted read")
            return super().read(size)

    body = Body(b"x" * 2000 + b"never returned")
    failure = urllib.error.HTTPError(url, 403, "Forbidden", {}, body)
    opener = SimpleNamespace(open=Mock(side_effect=failure))
    monkeypatch.setattr(urllib.request, "build_opener", lambda *_: opener)

    with pytest.raises(TimeoutError if interrupted else RuntimeError) as caught:
        if client == "preconditions":
            preconditions.get_json(url, None, api_version="2022-11-28")
        else:
            inventory.GitHubClient(
                "example/project", "fixture", api_url="https://api.github.com",
            ).json("releases")

    assert opener.open.call_count == 1
    assert body.closed
    if interrupted:
        assert str(caught.value) == "interrupted read"
    else:
        assert caught.value.__cause__ is failure
        assert str(caught.value) == f"GitHub API {url} failed with HTTP 403: " + "x" * 2000


def test_published_notes_http_fallback_closes_error_without_losing_status(monkeypatch):
    failure = urllib.error.HTTPError("https://api.github.com", 404, "Not Found", {}, None)
    monkeypatch.setattr(notes.shutil, "which", lambda _command: None)
    monkeypatch.setattr(notes, "urlopen", Mock(side_effect=failure))
    with pytest.raises(RuntimeError, match="HTTP Error 404") as caught:
        notes.load_release_json(repository="example/project", tag="v1.2.3", release_json=None, timeout=1)
    assert caught.value.__cause__ is failure
    assert failure.closed


def test_governance_http_refusal_closes_without_cli_retry(monkeypatch):
    failure = urllib.error.HTTPError("https://api.github.com", 403, "Forbidden", {}, None)
    monkeypatch.setenv("GH_TOKEN", "fixture")
    monkeypatch.setattr(governance, "urlopen", Mock(side_effect=failure))
    monkeypatch.setattr(governance.shutil, "which", Mock(side_effect=AssertionError("unexpected retry")))
    with pytest.raises(RuntimeError, match="branch-protection request failed: HTTP Error 403") as caught:
        governance.fetch_protection("example/project", "main")
    assert caught.value.__cause__ is failure
    assert failure.closed


@pytest.mark.parametrize("consumer, timeout", [
    ("metadata", 60), ("installer", 120), ("checksum", 30), ("source", 45), ("managed", 1),
])
def test_downloaders_close_rejected_streams_and_propagate_original_failure(monkeypatch, consumer, timeout):
    url = "https://example.invalid/download"
    failure = urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
    fetch = Mock(side_effect=failure)
    monkeypatch.setattr(urllib.request, "urlopen", fetch)
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    with pytest.raises(urllib.error.HTTPError) as caught:
        if consumer == "metadata":
            native.api_json("releases")
        elif consumer == "installer":
            native._open_release_response(url, timeout=120)
        elif consumer == "checksum":
            preview.fetch_upstream_checksum("fixture", url, "fixture.tar.gz")
        elif consumer == "source":
            from scripts import prepare_protected_linux_cargo

            prepare_protected_linux_cargo.download_locked_source(url, "0" * 64)
        else:
            from scripts import smoke_managed_process_lifecycle

            smoke_managed_process_lifecycle.verify_http_proof("http://127.0.0.1/proof.txt", b"proof")
    assert caught.value is failure
    assert failure.closed
    assert fetch.call_count == 1
    assert fetch.call_args.kwargs["timeout"] == timeout


@pytest.mark.parametrize("probe", ["mobile", "web"])
def test_health_probes_close_http_errors_before_waiting(monkeypatch, probe):
    url = "http://127.0.0.1:8000/health"
    failure = urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
    fetch = Mock(side_effect=failure)

    def wait(seconds):
        assert failure.closed
        assert seconds == 1

    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 1]), sleep=wait)
    if probe == "mobile":
        monkeypatch.setattr(mobile, "time", clock)
        monkeypatch.setattr(mobile.urllib.request, "urlopen", fetch)
        with pytest.raises(SystemExit, match="HTTP Error 503"):
            mobile.wait_for_web_url(url, timeout_seconds=1)
    else:
        monkeypatch.setattr(drill, "time", clock)
        monkeypatch.setattr(drill, "build_opener", lambda *_: SimpleNamespace(open=fetch))
        with pytest.raises(drill.DrillError, match="HTTP Error 503"):
            drill.wait_for_health(url, timeout_seconds=1)
    fetch.assert_called_once_with(url, timeout=3)
