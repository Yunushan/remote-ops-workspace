"""Replay synthetic local terminal bytes. No Qt, shell or network is required."""

from __future__ import annotations

import argparse
import codecs
import hashlib
import json
import math
import platform
import sys
from dataclasses import astuple
from pathlib import Path
from time import perf_counter_ns

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from remote_ops_workspace import __version__
from remote_ops_workspace.terminal_emulation import AnsiTerminalTranscript

BATCH = 16 * 1024
SIZE = 1024 * 1024
GRID = (120, 36)
LINE = "2026-12-15 12:34:56  INFO  worker=05 status=ok  records=1043 elapsed=18ms".ljust(78) + "\r\n"
COLOR = LINE.replace("INFO", "\x1b[32mINFO\x1b[0m")
MIXED = (
    "echo 界e\u0301\r\n\x1b[32mgreen\x1b[0m\r\n"
    "\x1b]7;file:///tmp/replay\x1b\\\x1b[6n"
    "progress 0%\rprogress 100%\x1b[K\r\n"
    "\x1b[?1049h\x1b[?2004h\x1b[3;4Heditor\x1b[6n\x1b[?1049l"
    "done\t!\x1b[31"
).encode()
FIXTURES = ("plain", "colored", "alternate", "mixed")


def fixture(name: str) -> bytes:
    if name == "mixed":
        return MIXED
    if name == "alternate":
        frame = "".join(f"\x1b[{row};1H\x1b[36m{LINE[:-2]}\x1b[0m" for row in range(1, 30))
        unit = frame.encode()
        prefix = b"\x1b[?1049h"
    else:
        unit = {"plain": LINE, "colored": COLOR}[name].encode()
        prefix = b""
    return (prefix + unit * (SIZE // len(unit) + 1))[:SIZE]


def p95(values: list[float]) -> float:
    """Nearest rank, calculated separately for each run."""
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def digest(model: AnsiTerminalTranscript) -> str:
    """Hash public output, including style boundaries, without exposing any text."""
    data = {
        "screen": model.screen_text(),
        "styles": [(f.start, f.end, astuple(f.style)) for f in model.styled_fragments(screen=True)],
        "start": model.transcript_start_row(),
        "cursor": (model.cursor_display_position(), model.cursor_style, model.cursor_visible),
        "modes": (
            model.alternate_screen_active, model.bracketed_paste_active,
            model.application_cursor_keys_active, model.origin_mode_active,
            model.insert_mode_active, model.auto_wrap_active, model.sgr_mouse_tracking_mode,
        ),
    }
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def replay(name: str, batch: int = BATCH) -> dict:
    if batch <= 0:
        raise ValueError("batch size must be positive")
    stream = fixture(name)
    model = AnsiTerminalTranscript()
    model.set_screen_size(*GRID)
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    events: list[tuple[str, str]] = []
    samples = []

    def report(uri: str) -> None:
        events.append(("directory", uri))

    for pos in range(0, len(stream), batch):
        chunk = stream[pos:pos + batch]
        text = decoder.decode(chunk, final=pos + len(chunk) == len(stream))
        start = perf_counter_ns()
        view = model.feed(text, directory_report=report)
        elapsed = (perf_counter_ns() - start) / 1e6
        events.extend(("reply", value.hex()) for value in model.take_pending_responses())
        samples.append({
            "bytes": len(chunk), "feed_ms": elapsed,
            "text_sha256": hashlib.sha256(view.encode()).hexdigest(),
        })
    ms = [sample["feed_ms"] for sample in samples]
    before_eof = digest(model)
    final = model.end_of_stream()
    return {
        "fixture": name, "bytes": len(stream), "sha256": hashlib.sha256(stream).hexdigest(),
        "batch_bytes": batch, "batches": len(samples), "grid": GRID,
        "scrollback_limit": model.max_scrollback_lines, "rows": final.count("\n") + 1,
        "feed_ms": sum(ms), "p95_feed_ms": p95(ms),
        "events": events, "before_eof_sha256": before_eof, "final_sha256": digest(model),
        "samples": samples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=FIXTURES, action="append")
    parser.add_argument(
        "--batch-bytes", type=int,
        help="Override the packet size for each selected fixture (default 16 KiB, or 1 byte for mixed)",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.batch_bytes is not None and args.batch_bytes <= 0:
        parser.error("--batch-bytes must be positive")
    results = {
        "schema": 1, "app": __version__, "python": platform.python_version(),
        "platform": platform.system(), "machine": platform.machine(),
        "runs": [
            replay(name, args.batch_bytes or (1 if name == "mixed" else BATCH))
            for name in (args.fixture or FIXTURES)
        ],
    }
    payload = json.dumps(results, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
