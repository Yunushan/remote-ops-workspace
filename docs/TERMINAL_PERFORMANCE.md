# Terminal performance measurements

## Replay the terminal model

From a source checkout with a supported CPython, run the same deterministic streams twice.

```sh
python scripts/benchmark_terminal.py --output first.json
python scripts/benchmark_terminal.py --output second.json
python -m pytest -q tests/test_terminal_replay.py
```

Save local reports outside the commit. Omit `--output` for standard output or repeat `--fixture` to select streams. Compare the per-batch text digests, byte counts, event sequence, row counts, fixture hashes and final state hashes with the same build and across candidates. The final state includes the screen, styles, cursor and input modes. The alternate screen has a separate digest before EOF restores the primary buffer.

The plain and colored fixtures each send 1 MiB in 64 batches through a fresh 120 × 36 model with a 10,000-line history. The alternate fixture continuously redraws a synthetic editor screen. The short mixed fixture splits every byte of a wide glyph, combining mark, directory report, cursor queries and escape sequences. It ends inside a control sequence. No recorded sessions, external hosts, Qt installation or credentials are needed.

Only `feed()` is timed. Decoding, hashing and fixture generation stay outside the timer. Use the per-run nearest-rank p95 and the sum of batch durations to locate model costs. Keep absolute timings out of CI assertions.

## Measure the desktop separately

Run the visible application under an isolated profile on the same Windows x64 machine, power plan and display scale. Record the source SHA, CPU, memory, Python, Qt, application version, font and viewport. Use one foreground session alone and then with nine background sessions. Each session should receive a staggered 16 KiB burst every 250 ms, alternating plain and colored data. Warm up for 10 seconds. Dispatch 240 uniquely numbered echo requests over 60 seconds. Measure dispatch through completion of the first visible Qt paint containing each marker.

Preserve raw samples, pending and delivered bytes, missed deadlines and lost, repeated or misordered echoes. Compare five paired runs per configuration, alternating which build goes first. Record startup, tab switches, preset changes, idle CPU, peak resident memory and cleanup in separate trials. Keep profiling separate from latency timing. A model replay cannot establish desktop responsiveness.
