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

To measure short reads as history fills, run the plain replay with both complete rows and split rows. The plain fixture has 80-byte rows. Compare each packet size against the same size on the other build. The final screen and styles should also agree across packet sizes.

```sh
python scripts/benchmark_terminal.py --fixture plain --batch-bytes 240 --output complete.json
python scripts/benchmark_terminal.py --fixture plain --batch-bytes 256 --output split.json
```

Only `feed()` is timed. Decoding, hashing and fixture generation stay outside the timer. Use the per-run nearest-rank p95 and the sum of batch durations to locate model costs. Keep absolute timings out of CI assertions.

## Measure the desktop separately

Run the visible application under an isolated profile on the same Windows x64 machine, power plan and display scale. Record the source SHA, CPU, memory, Python, Qt, application version, font and viewport. Use one foreground session alone and then with nine background sessions. Each session should receive a staggered 16 KiB burst every 250 ms, alternating plain and colored data. Warm up for 10 seconds. Dispatch 240 uniquely numbered echo requests over 60 seconds. Measure dispatch through completion of the first visible Qt paint containing each marker.

Preserve raw samples, pending and delivered bytes, missed deadlines and lost, repeated or misordered echoes. Compare five paired runs per configuration, alternating which build goes first. Record startup, tab switches, preset changes, idle CPU, peak resident memory and cleanup in separate trials. Keep profiling separate from latency timing. A model replay cannot establish desktop responsiveness.

### Collect a Windows comparison

Use the desktop extra and native Qt platform on an unlocked desktop. Keep the test window visible. Run from a clean source checkout. Use different output paths for every trial.

```powershell
$env:QT_QPA_PLATFORM = 'windows'
python scripts/benchmark_desktop.py --sessions 1 --output one.json
python scripts/benchmark_desktop.py --sessions 10 --output ten.json
python scripts/benchmark_desktop.py --sessions 10 --mode interaction --output switches.json
```

Use `--smoke` to validate the setup first. Exclude smoke runs and profiles from performance comparisons. For a system at 125% scaling, a process-local `QT_SCALE_FACTOR=0.8` gives an effective 100% scale. Verify the recorded scale and 120 × 36 grids. The script uses a temporary application home, the actual Native window and local Python child processes. It requires no SSH service. This measures the pipe backend. Test ConPTY, SSH and remote hosts separately.

- Each foreground request travels through the terminal input path. Its reply is the last complete line of a 16 KiB frame. The background children use independent staggered schedules. The end of a paint covering a matching visible line is the timing endpoint. Monitor refresh time and human input devices are outside the measurement.
- Inspect `timer_late_ms` and `dispatch_s` alongside `samples_ms`. A slow event loop can delay dispatch. Review queue depths, warm-up, byte counts, ordering and frame digests before drawing a conclusion. A missed paint produces a null p95 and a nonzero exit after writing the diagnostic JSON. Never impute a missing sample or average incomplete runs.
- `scheduled_paint_samples_ms` measures from the planned dispatch through the matching visible paint. `scheduled_paint_p95_ms` uses that interval for complete, visible runs. `worst_scheduled_paint` splits the longest measured interval into time before dispatch and time after dispatch. The existing `p95_ms` continues to measure from actual dispatch.
- Keep the window visible and leave tab selection to the benchmark. If a switch is interrupted, keep the failed attempt and repeat both builds. A timeout reports the target and current tab indices, exposure, paint count, viewport updates and transition guards. Investigate unexpected timeouts before comparing timings.
- Interaction mode records startup to the first painted prompt, 60 seconds idle, 30 tab switches, ten Native → MobaXterm-style → Native round trips and ten extra open/close cycles. The Windows counters sum the application and its own echo processes. Idle CPU is normalized across logical processors. The sampled working set can count shared pages in several processes.
- For each workload collect five fresh runs per build. Alternate the order within each pair. Keep the exact code hashes, environment, raw reports and all failures. Run the same harness against each build. The measurements are local evidence. They do not change release requirements.

### Use the same harness for a separate runtime checkout

From the checkout containing the benchmark, use a fresh PowerShell session and point `PYTHONPATH` at the other checkout's `src` directory. The module entry point honors this path. The standalone script above uses the runtime beside it.

```powershell
$env:PYTHONPATH = (Resolve-Path '..\candidate\src').Path
python -B -c "from scripts.benchmark_desktop import main; main()" --sessions 10 --output ten-candidate.json
```

Check that `harness_sha256` matches across both builds and that `source_sha256` identifies each selected runtime. The benchmark waits for each visible terminal to finish negotiating its grid before changing tabs. `queued_at_end` samples the application buffer at the end of dispatch. `queued_after_drain` samples it after the expected bytes have reached the decoder. Neither counter measures bytes still in the operating system pipe. The per-session byte totals and hashes check the full stream.

### Investigating timer gaps

Use `--sessions 50` for a separate capacity run. The load report keeps
`max_event_gap_ms` and adds `longest_timer_gap`. Its start is relative to the
scheduled warmup start and may be negative. The zero-based sample indexes
refer to completed measured replies whose dispatch-to-paint intervals overlap
the gap. A delay before dispatch can leave this list empty. Inspect
`timer_late_ms` and missing replies separately. Overlap alone does not identify
the cause of a delay. Interaction checks require a paint on the selected tab.

Load reports also include `visibility_events` with elapsed milliseconds from
observer setup, the Qt window state and the foreground paint count. Hiding or
minimizing the window invalidates the P95 even if all echoes eventually paint.
The CLI saves the raw report before returning an error. A windowed state alone
does not prove the viewport was exposed or receiving updates.

For a reply still outstanding at the next dispatch, inspect
`first_pending_at_dispatch`. Compare it with `pending_after_drain` if echoes
remain missing. Both snapshots omit terminal text. Sample zero is the first
measured echo and negative indexes refer to warmup. A pending reply can
still paint later. Compare decoded bytes with expected bytes, the queue,
window exposure, update state and scroll position before attributing a miss
to rendering. For example, a minimized window may decode everything while
the viewport receives no paints. Keep the interrupted report and repeat the
pair with the window visible. Never impute a latency for missing samples.

The 15- and 25-session loads supplement the 1-, 10- and 50-session runs.
Report the number of complete pairs alongside median run P95, process CPU
time and peak resident memory. Keep the ten-session migration gate separate
from these capacity measurements.

For painted replies over 50 ms, `slow_paints` splits the interval at entry
and return of the decoder callback that completed the 16 KiB frame.
`final_chunk_ms` includes dispatch through delivery of the last chunk and
any earlier chunk processing. `callback_ms` includes synchronous document
work. `after_callback_ms` covers the remaining wait for a confirmed paint
and can be negative if painting was reentrant. Coalesced frames share a
callback. Compare these intervals with timer gaps and queue observations.
They measure elapsed time, not CPU attribution. Missing replies remain
in the pending diagnostics and never receive a synthetic paint time.

Use `--varied` with the desktop load benchmark for interleaved logs. Every
16 KiB frame contains different worker and row numbers, widths, and plain
and ANSI-styled messages. Run both builds with the same harness and workload.
Keep these results separate from the repeated-line workload used for the
ten-session migration decision.

For each slow echo, `wait_for_paint_ms` measures the interval from return of
the final decoder callback to entry into the matching Qt paint handler.
`paint_handler_ms` measures elapsed time in that handler through the paint
observation. Together they account for `after_callback_ms`. The number of
10 ms timer callbacks in the waiting interval is `timer_beats_while_waiting`.
A long wait without callbacks is consistent with an event loop stall.
It cannot distinguish CPU scheduling, blocking code and Qt event delivery.
The handler measurement does not include monitor presentation.

### Tracing stalls

Use a separate diagnostic run to distinguish a busy GUI thread from an
interval where it received little CPU. Keep tracing off in acceptance runs.

~~~powershell
python scripts/benchmark_desktop.py --sessions 50 --trace --output trace.json
~~~

Read each row of `trace.events` using `trace.columns`. Times are cumulative
microseconds from observer setup. Subtract the endpoints of a long interval
to get elapsed time, GUI thread CPU and application CPU, excluding the
synthetic producer processes. Windows CPU clocks can advance in coarse
ticks. Use long windows and avoid estimating CPU shares from individual
short events. A gap with little GUI CPU could reflect a wait, preemption
or another thread holding the interpreter lock. It does not prove which.

Dispatch, echo and resource indexes include warmup. Subtract `trace.warmup`
to match measured indexes in `slow_paints`. Decoder indexes identify sessions
with zero in front. GC indexes identify generations. Awake and about-to-block
counters track dispatcher signals. The event filters observe the main window,
foreground viewport, process and flush timer. A paint event alone does not
prove an echo became visible. Only a matched visible marker completes it.

For a native CPU profile, align monotonic seconds with `trace.epoch_s` and
match the GUI and pipe thread IDs within this run only. The trace stores no
terminal text or user input. It stops collecting after 100,000 rows and
counts omitted rows in `trace.dropped`. Discard truncated intervals from
attribution. Never pool traced runs with uninstrumented latency results.
