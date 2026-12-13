from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("channel", "reference", "reviewed", "expected_status"),
    [
        ("host-channel", "host-review", "true", 0),
        ("", "host-review", "true", 2),
        ("other-channel", "host-review", "true", 2),
        ("host-channel", "", "true", 2),
        ("host-channel", "other-review", "true", 2),
        ("host-channel", "host-review", "", 2),
        ("host-channel", "host-review", "false", 2),
    ],
)
def test_linux_smoke_keeps_independent_host_review_inputs(
    channel, reference, reviewed, expected_status,
):
    if os.name == "nt":
        git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
        bash = str(git_bash) if git_bash.is_file() else None
    else:
        bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash is unavailable")
    source = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")
    # Execute the real snapshot, TSV parser and review validation. Installer,
    # architecture and host-mutation commands are outside these blocks.
    snapshot_start = source.index("SMOKE_SECURITY_UPDATE_CHANNEL=")
    snapshot_end = source.index("\n\nwhile [[ $#", snapshot_start)
    parser_start = source.index("  while IFS=$'\\t' read -r key value; do")
    parser_end = source.index('\n  require_builder_match "target"', parser_start)
    review_start = source.index(
        '  require_builder_value "security_patch_evidence.security_update_channel"',
        parser_end,
    )
    review_end = source.index('\nfi\n\ncase "$ARCH"', review_start)
    script = (
        "set -euo pipefail\nTARGET=linux-i386\n"
        + source[snapshot_start:snapshot_end] + "\n"
        + source[parser_start:parser_end] + "\n"
        + source[review_start:review_end] + "\n"
    )
    env = {
        **os.environ,
        "ROW_LINUX_SECURITY_UPDATE_CHANNEL": channel,
        "ROW_LINUX_CVE_REVIEW_REFERENCE": reference,
        "ROW_LINUX_CVE_PATCH_REVIEWED": reviewed,
        "BUILDER_BINDING_TSV": (
            "security_update_channel\thost-channel\ncve_review_reference\thost-review"
        ),
    }
    result = subprocess.run(
        [bash, "--noprofile", "--norc", "-c", script],
        env=env, capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == expected_status, result.stderr
    if expected_status:
        assert (
            "requires an explicit CVE patch review"
            if reviewed != "true" else "must match smoke value"
        ) in result.stderr


def test_native_installer_smoke_checker_passes_current_tree() -> None:
    checker = _load_checker()

    assert checker.main() == 0


def test_windows_gui_smoke_rejects_a_hidden_launch() -> None:
    checker = _load_checker()
    source = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8")
    assert checker.check_gui_runtime_script("windows", source) == []

    hidden = source.replace("-WindowStyle Normal", "-WindowStyle Hidden")
    errors = checker.check_gui_runtime_script("windows", hidden)

    assert "windows native GUI smoke missing normal GUI launch" in errors


def test_native_installer_smoke_contract_covers_required_formats() -> None:
    config = json.loads(Path("configs/native_installer_smoke.json").read_text(encoding="utf-8"))
    formats = {
        item["format"]
        for platform in config["platforms"].values()
        for item in platform["formats"]
    }

    assert config["schema_version"] == 2
    assert formats == {"exe", "msi", "dmg", "pkg", "deb", "rpm", "AppImage"}
    assert config["runtime_resource_probe"] == {
        "command": "platforms --json",
        "required_json_arrays": ["release_architectures", "windows_legacy_targets"],
        "lifecycle_steps": ["verify", "upgrade"],
    }
    for platform in config["platforms"].values():
        for item in platform["formats"]:
            assert "platforms --json" in item["lifecycle"]["verify"]
            assert "platforms --json" in item["lifecycle"]["upgrade"]


def test_native_installer_smoke_checker_rejects_weakened_runtime_resource_probe() -> None:
    checker = _load_checker()
    config = json.loads(Path("configs/native_installer_smoke.json").read_text(encoding="utf-8"))
    config["runtime_resource_probe"]["command"] = "--version"
    config["platforms"]["windows"]["formats"][0]["lifecycle"]["upgrade"] = (
        "rerun setup without consuming packaged resources"
    )

    errors = checker.check_config_schema(config)

    assert "runtime_resource_probe command must be 'platforms --json'" in errors
    assert (
        "windows exe lifecycle upgrade must execute platforms --json from the installed artifact"
        in errors
    )


def test_native_installer_smoke_scripts_consume_installed_runtime_resources() -> None:
    windows = Path("scripts/smoke_windows_native.ps1").read_text(encoding="utf-8")
    linux = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")
    macos = Path("scripts/smoke_macos_native.sh").read_text(encoding="utf-8")
    macos_builder = Path("scripts/make_macos_native.sh").read_text(encoding="utf-8")

    for source in (windows, linux, macos):
        assert "platforms --json" in source
        assert "release_architectures" in source
        assert "windows_legacy_targets" in source
        assert "native installer smoke runtime resources:" in source
    assert "Test-RowRuntimeResources" in windows
    assert "verify_row_runtime_resources" in linux
    assert "verify_app_runtime_resources" in macos
    assert "Contents/MacOS" in macos
    assert "sys.argv[1:]" in macos_builder
    assert 'main(arguments or ["gui"])' in macos_builder
    stamp = '"$PYTHON_BIN" -I "$ROOT/scripts/macos_bundle_version.py" "$APP_INFO" "$VERSION" --write'
    assert macos_builder.index(stamp) < macos_builder.index('sign_macos_artifact "$APP_PATH"')
    verify = 'python3 -I "$ROOT/scripts/macos_bundle_version.py" "$app/Contents/Info.plist" "$VERSION"'
    assert verify in macos.split("candidate_check_bundle() {", 1)[1].split("\n}", 1)[0]


@pytest.mark.parametrize("fmt", [plistlib.FMT_XML, plistlib.FMT_BINARY])
def test_macos_bundle_release_and_build_versions(tmp_path: Path, fmt) -> None:
    path = tmp_path / "Test App.app" / "Contents" / "Info.plist"
    path.parent.mkdir(parents=True)
    info = {"CFBundleShortVersionString": "0.0.0", "CFBundleExecutable": "Test App", "LSMinimumSystemVersion": "14.4.0"}
    path.write_bytes(plistlib.dumps(info, fmt=fmt))
    command = [sys.executable, "-I", "scripts/macos_bundle_version.py", str(path), "2.3.45"]
    subprocess.run([*command, "--write"], check=True)
    expected = dict(info, CFBundleShortVersionString="2.3.45", CFBundleVersion="2.3.45")
    assert plistlib.loads(path.read_bytes(), fmt=fmt) == expected
    subprocess.run(command, check=True)

    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        for value in (None, "0.0.0"):
            changed = expected.copy()
            if value is None:
                del changed[key]
            else:
                changed[key] = value
            data = plistlib.dumps(changed, fmt=fmt)
            path.write_bytes(data)
            result = subprocess.run(command, capture_output=True, text=True, check=False)
            assert result.returncode != 0 and key in result.stderr
            assert path.read_bytes() == data


def test_runtime_resource_script_checker_rejects_missing_installed_probe(
    tmp_path: Path,
) -> None:
    checker = _load_checker()
    script = tmp_path / "smoke_windows_native.ps1"
    script.write_text("install verify upgrade uninstall", encoding="utf-8")

    errors = checker.check_runtime_resource_script("windows", script, script.read_text())

    assert any("installed CLI platform catalog invocation" in error for error in errors)
    assert any("release architecture resource assertion" in error for error in errors)


def test_linux_rpm_smoke_uses_nodeps_on_ubuntu_runner() -> None:
    config = json.loads(Path("configs/native_installer_smoke.json").read_text(encoding="utf-8"))
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")
    rpm_lifecycle = next(
        item["lifecycle"]
        for item in config["platforms"]["linux"]["formats"]
        if item["format"] == "rpm"
    )

    assert "--nodeps" in rpm_lifecycle["install"]
    assert "--nodeps" in rpm_lifecycle["upgrade"]
    assert "--nodeps" in rpm_lifecycle["uninstall"]
    assert "rpm -Uvh --nodeps --replacepkgs" in script
    assert "rpm -e --nodeps remote-ops-workspace" in script


def test_linux_smoke_requires_source_head_sha_for_target_bound_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert "--source-head-sha is required with --target" in script
    assert "--source-head-sha requires --target" in script
    assert "--source-head-sha must be a 40-character lowercase Git SHA" in script
    assert "native installer smoke source head sha: $SOURCE_HEAD_SHA" in script


def test_linux_smoke_binds_source_head_sha_to_git_checkout_for_target_bound_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert 'SMOKE_GIT_HEAD_SHA="$(git rev-parse HEAD 2>/dev/null || true)"' in script
    assert "target $TARGET requires git rev-parse HEAD for source head binding" in script
    assert "does not match git HEAD $SMOKE_GIT_HEAD_SHA" in script
    assert "native installer smoke git head sha: $SMOKE_GIT_HEAD_SHA" in script


def test_linux_smoke_requires_workflow_run_attempt_for_target_bound_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert "--workflow-run-attempt is required with --target" in script
    assert "--workflow-run-attempt requires --target" in script
    assert "--workflow-run-attempt must be a positive integer" in script
    assert "native installer smoke workflow run attempt: $WORKFLOW_RUN_ATTEMPT" in script


def test_linux_smoke_requires_builder_evidence_for_target_bound_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert "--builder-evidence is required with --target" in script
    assert "--builder-evidence requires --target" in script
    assert "target $TARGET builder evidence file missing" in script
    assert "BUILDER_BINDING_TSV" in script
    assert 'require_builder_match "target"' in script
    assert 'require_builder_match "release_tag"' in script
    assert 'require_builder_match "workflow_run_url"' in script
    assert 'require_builder_match "workflow_run_attempt"' in script
    assert 'require_builder_match "source_head_sha"' in script
    assert 'require_builder_match "observed_git_head_sha"' in script
    assert 'require_builder_match "security_patch_evidence.python_ssl_openssl"' in script
    assert 'require_builder_match "security_patch_evidence.openssl_cli_version"' in script
    assert 'require_builder_value "security_patch_evidence.security_update_channel"' in script
    assert 'require_builder_value "security_patch_evidence.cve_review_reference"' in script
    assert 'require_builder_match "security_patch_evidence.security_update_channel"' in script
    assert 'require_builder_match "security_patch_evidence.cve_review_reference"' in script
    assert "native installer smoke builder evidence: $BUILDER_EVIDENCE" in script


def test_linux_smoke_binds_github_actions_environment_when_available() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert "--workflow-run-url must be canonical without surrounding whitespace or trailing slash" in script
    assert "--workflow-run-url must be a GitHub Actions run URL" in script
    assert 'REQUESTED_WORKFLOW_RUN_ID="$WORKFLOW_RUN_URL"' in script
    assert 'REQUESTED_WORKFLOW_RUN_ID="${WORKFLOW_RUN_URL%/}"' not in script
    assert "[^/[:space:]]+" in script
    assert 'REQUESTED_WORKFLOW_REPOSITORY="${WORKFLOW_RUN_URL#https://github.com/}"' in script
    assert "GITHUB_SHA" in script
    assert "must match --source-head-sha" in script
    assert "GITHUB_RUN_ATTEMPT" in script
    assert "must match --workflow-run-attempt" in script
    assert "GITHUB_RUN_ID" in script
    assert "GITHUB_REPOSITORY" in script
    assert "must match --workflow-run-url" in script


def test_linux_smoke_binds_runtime_architecture_for_protected_targets() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert 'SMOKE_UNAME_MACHINE="$(uname -m)"' in script
    assert 'SMOKE_DPKG_ARCH="$(dpkg --print-architecture)"' in script
    assert 'SMOKE_USERLAND_BITS="$(getconf LONG_BIT)"' in script
    assert "target $TARGET must smoke on dpkg architecture i386" in script
    assert "target $TARGET must smoke on dpkg architecture armhf" in script
    assert "target $TARGET must smoke on a 32-bit userland" in script
    assert "native installer smoke uname machine: $SMOKE_UNAME_MACHINE" in script
    assert "native installer smoke dpkg architecture: $SMOKE_DPKG_ARCH" in script
    assert "native installer smoke userland bits: $SMOKE_USERLAND_BITS" in script


def test_linux_smoke_emits_sanitized_identity_for_target_bound_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert 'SMOKE_OBSERVED_AT_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"' in script
    assert 'REQUESTED_WORKFLOW_RUN_ID="$WORKFLOW_RUN_URL"' in script
    assert "native installer smoke host label: $SMOKE_HOST_LABEL" in script
    assert "native installer smoke evidence run id: $SMOKE_EVIDENCE_RUN_ID" in script
    assert "native installer smoke observed at utc: $SMOKE_OBSERVED_AT_UTC" in script


def test_linux_smoke_binds_security_lines_to_builder_evidence() -> None:
    script = Path("scripts/smoke_linux_native.sh").read_text(encoding="utf-8")

    assert "openssl version | tr '[:upper:]' '[:lower:]'" in script
    assert 'SMOKE_SECURITY_UPDATE_CHANNEL="${ROW_LINUX_SECURITY_UPDATE_CHANNEL:-}"' in script
    assert 'SMOKE_CVE_REVIEW_REFERENCE="${ROW_LINUX_CVE_REVIEW_REFERENCE:-}"' in script
    assert 'if [[ "${ROW_LINUX_CVE_PATCH_REVIEWED:-}" != "true" ]]; then' in script
    assert 'BUILDER_SECURITY_UPDATE_CHANNEL="$value"' in script
    assert 'BUILDER_CVE_REVIEW_REFERENCE="$value"' in script
    assert "SMOKE_SECURITY_UPDATE_CHANNEL" in script
    assert "SMOKE_CVE_REVIEW_REFERENCE" in script
    assert "native installer smoke security update channel: $SMOKE_SECURITY_UPDATE_CHANNEL" in script
    assert "native installer smoke CVE review reference: $SMOKE_CVE_REVIEW_REFERENCE" in script


def test_native_installer_smoke_checker_requires_linux_canonical_workflow_url() -> None:
    checker = _load_checker()
    script = Path("scripts/smoke_linux_native.sh")
    text = script.read_text(encoding="utf-8").replace(
        "--workflow-run-url must be canonical without surrounding whitespace or trailing slash",
        "--workflow-run-url permits trailing slash",
    )

    errors = checker.check_linux_smoke_source_binding(script, text)

    assert (
        "scripts/smoke_linux_native.sh missing Linux smoke workflow run URL canonical validation: "
        "--workflow-run-url must be canonical without surrounding whitespace or trailing slash"
    ) in errors


def test_native_installer_smoke_checker_requires_linux_smoke_identity_contract(tmp_path: Path) -> None:
    checker = _load_checker()
    script = tmp_path / "smoke_linux_native.sh"
    text = """
--workflow-run-url must be canonical without surrounding whitespace or trailing slash
--workflow-run-url must be a GitHub Actions run URL
REQUESTED_WORKFLOW_RUN_ID="$WORKFLOW_RUN_URL"
REQUESTED_WORKFLOW_REPOSITORY="${WORKFLOW_RUN_URL#https://github.com/}"
GITHUB_SHA
must match --source-head-sha
GITHUB_RUN_ATTEMPT
must match --workflow-run-attempt
GITHUB_RUN_ID
GITHUB_REPOSITORY
must match --workflow-run-url
"""

    errors = checker.check_linux_smoke_source_binding(script, text)

    assert any(
        error.endswith(
            "missing Linux smoke target/architecture mismatch failure: "
            "target $TARGET does not match smoke arch $ARCH"
        )
        for error in errors
    )
    assert any(
        error.endswith(
            "missing Linux smoke UTC observation timestamp capture: "
            'SMOKE_OBSERVED_AT_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"'
        )
        for error in errors
    )
    assert any(
        error.endswith(
            "missing Linux smoke builder evidence requirement: "
            "--builder-evidence is required with --target"
        )
        for error in errors
    )
    assert any(
        error.endswith(
            "missing Linux smoke builder-bound smoke host label: "
            "native installer smoke host label: $SMOKE_HOST_LABEL"
        )
        for error in errors
    )
    assert any(
        error.endswith(
            "missing Linux smoke builder-bound smoke evidence run id: "
            "native installer smoke evidence run id: $SMOKE_EVIDENCE_RUN_ID"
        )
        for error in errors
    )
    assert any(
        error.endswith(
            "missing Linux smoke UTC observation timestamp evidence line: "
            "native installer smoke observed at utc: $SMOKE_OBSERVED_AT_UTC"
        )
        for error in errors
    )


@pytest.mark.parametrize("absolute", [False, True])
def test_linux_smoke_resolves_artifact_directory(tmp_path: Path, absolute: bool) -> None:
    if sys.platform != "linux" or not all(
        shutil.which(command) for command in ("bash", "dpkg", "getconf", "openssl")
    ):
        pytest.skip("Linux installer smoke tools are unavailable")
    checkout = tmp_path / "checkout"
    scripts = checkout / "scripts"
    scripts.mkdir(parents=True)
    script = scripts / "smoke_linux_native.sh"
    shutil.copyfile(Path("scripts/smoke_linux_native.sh"), script)
    dist = (tmp_path if absolute else checkout) / "installer output"
    dist.mkdir()
    (dist / "remote-ops-workspace-v1.2.3-linux-i386.deb").touch()
    missing_rpm = dist / "remote-ops-workspace-v1.2.3-linux-i686.rpm"

    result = subprocess.run(
        [
            "bash", str(script), "--arch", "i386", "--version", "1.2.3",
            "--dist", str(dist if absolute else dist.relative_to(checkout)),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert result.returncode == 1
    assert result.stderr.rstrip() == f"native installer smoke artifact missing: {missing_rpm}"


def _load_checker():
    path = Path("scripts/check_native_installer_smoke.py")
    spec = importlib.util.spec_from_file_location("native_installer_smoke_checker", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
