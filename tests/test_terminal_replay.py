"""Only correctness is asserted here. Shared CI runner timings are noisy."""

import hashlib
import json
import sys

import pytest

from scripts import benchmark_terminal as benchmark


def test_fixture_identity_and_size():
    for name, sha in {
        "plain": "f02f2d0c0e86ebabc309dd0519c7b6895700d9f64524a238985bd1b84762b517",
        "colored": "5ce326c7015e120f1e12079163a71dfe74e414cf64e6bfba2f9d8f6d9a87901e",
    }.items():
        stream = benchmark.fixture(name)
        assert len(stream) == 1 << 20
        assert hashlib.sha256(stream).hexdigest() == sha
    assert benchmark.fixture("alternate").startswith(b"\x1b[?1049h")


@pytest.mark.parametrize("batch", [1, 7, benchmark.BATCH])
def test_split_utf8_style_escape_and_replies(batch):
    result = benchmark.replay("mixed", batch)
    assert sum(row["bytes"] for row in result["samples"]) == len(benchmark.MIXED)
    assert result["batches"] == (len(benchmark.MIXED) + batch - 1) // batch
    assert result["events"] == [
        ("directory", "file:///tmp/replay"),
        ("reply", b"\x1b[3;1R".hex()),
        ("reply", b"\x1b[3;10R".hex()),
    ]
    assert result["rows"] == 4
    assert result["final_sha256"] == (
        "e5ccd4bd249cef3b7f3395d3c52d26e2f95ac934ea0119ff745fa9b5bbcac60e"
    )
    assert result["before_eof_sha256"] == result["final_sha256"]


def test_replay_cli_packet_size(monkeypatch, capsys):
    args = ["benchmark_terminal.py", "--fixture", "mixed"]
    for extra, size in (([], 1), (["--batch-bytes", "7"], 7)):
        monkeypatch.setattr(sys, "argv", [*args, *extra])
        benchmark.main()
        [run] = json.loads(capsys.readouterr().out)["runs"]
        assert run["batch_bytes"] == size
        assert run["batches"] == (len(benchmark.MIXED) + size - 1) // size
    monkeypatch.setattr(sys, "argv", [*args, "--batch-bytes", "0"])
    with pytest.raises(SystemExit, match="2"):
        benchmark.main()
    assert "must be positive" in capsys.readouterr().err


def test_nearest_rank_and_invalid_chunk():
    assert benchmark.p95(list(range(240, 0, -1))) == 228
    assert benchmark.p95([7.0]) == 7.0
    with pytest.raises(ValueError, match="positive"):
        benchmark.replay("mixed", 0)
