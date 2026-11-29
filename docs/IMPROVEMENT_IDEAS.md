# Improvement Ideas

This document outlines potential improvements for the RTT ARM Cortex SWD/JTAG Logging GUI, prioritized around correctness, reliability, maintainability, testing, and usability.

## Implementation Status

The initial reliability and throughput pass implemented RTT chunk-safe decoding and batching, deterministic connection teardown, batched log processing, bounded logs/sample buffers, throttled and downsampled plotting, independent capture/plot selection, shared validated series parsing, atomic configuration storage, and headless tests of production logic. Remaining items below describe further hardening and larger architectural/UX work; hardware-backed GUI validation remains a separate integration step.

## 1. Fix Highest-Priority Correctness and Reliability Issues

### RTT Line Parsing Can Corrupt Valid Log Content

`line.lstrip('01')` in `libs/jlink/rtt_handler.py` removes **every leading `0` and `1`**, rather than removing a fixed two-byte header. For example, `101 temperature` becomes ` temperature`.

Remove the unconditional `lstrip`, document and narrowly handle any actual terminal protocol, and use an incremental UTF-8 decoder so characters split across RTT reads are not lost. Add chunk-boundary tests for UTF-8, ANSI escape sequences, CRLF, partial lines, and leading binary-looking digits.

### Connection Teardown and Failure State Are Racy

Currently, `disconnect()` closes J-Link before stopping and joining the reader thread. A reader failure can leave the GUI showing a connected state, and reconnection can overlap the previous reader.

Use a stop event and a deterministic lifecycle:

1. Mark reading as stopped.
2. Stop and join the reader thread.
3. Stop RTT and close J-Link in a `finally` block.
4. Surface asynchronous reader failures to the GUI.
5. Prevent reconnection while teardown is in progress.

Synchronous `connect()` on the GUI thread can also freeze the interface; consider moving it to a worker with visible progress and cancellation.

## 2. Separate Capture Activation from Plot Selection

Capture activation and plot selection currently influence each other:

- All saved series start active.
- Selecting plot series replaces the active capture list in `rtt_python_gui.py:769-775`.
- Adding one series activates every series in `rtt_python_gui.py:779-793`.

This conflicts with the independent activate/deactivate UI. Keep **capture enabled/disabled** independent from **which series are plotted**. Adding a series should activate only that series, and changing plot selections should never alter capture state.

## 3. Make Long-Running Sessions Bounded

`series_data` grows indefinitely, and queues and retained raw logs may also grow. The recorded-values view rebuilds the full history string every 100 ms, while plot refreshes reconstruct axes and resample complete histories.

Introduce configurable retention and backpressure policies, such as:

- Maximum samples per series
- Maximum retained log lines
- Maximum recording duration
- A rolling plot time window
- Bounded queues with explicit dropped-data accounting

Append values incrementally where possible, update Matplotlib line data instead of rebuilding figures, and downsample plot history. Expose incoming message rate, queue backlog, and dropped-message indicators rather than silently falling behind. This is especially important for acquisitions lasting hours or days.

## 4. Strengthen Pattern Handling

The numeric extractor in `rtt_python_gui.py:341-377` does not handle negative values, `.5`, `5.`, or scientific notation. Additional correctness issues include:

- The generator applies `re.escape()`, but extraction escapes the generated pattern again, so punctuation can cause generated patterns to fail.
- `fnmatch` performs a whole-line pre-match while `re.search` performs an unanchored match; these semantics disagree.
- `fnmatch` adds undocumented `?` and `[]` syntax and platform-dependent case behavior.
- A pattern without `<N>` is accepted but can terminate the processing thread when `match.lastindex` is `None`.

Implement one token-to-regex compiler, escape literal text exactly once, anchor intentionally, validate patterns at Add/Update time, and reuse compiled patterns. Test negative and scientific numbers, multiple captures, wildcards, punctuation from the generator, no captures, and malformed patterns.

## 5. Address Additional Quick Correctness Wins

- **Clear stale plots:** `-CLEAR-` empties series data but does not reset plot-length caches or redraw, unlike `-CLEAR_DATA-` (`rtt_python_gui.py:734-744`).
- **Prevent duplicate renames:** Update does not reject an existing destination name, so stored data can be overwritten (`rtt_python_gui.py:799-815`). Update selected plot names as well.
- **Allow MCU filters to be cleared:** The empty-filter case is ignored by a truthiness check, so the full list is not restored (`rtt_python_gui.py:977-982`). Preserve history/header entries while filtering.
- **Make MCU history genuinely recent:** Reusing an MCU should move it to the front (`rtt_python_gui.py:330-339`), and history should preferably update after a successful connection.
- **Surface configuration failures:** Avoid broad `except Exception: pass` behavior (`rtt_python_gui.py:294-314`). Log or display errors and write configuration atomically using a temporary file followed by replacement.
- **Avoid import-time side effects:** Configuration directories are created when the module is imported (`rtt_python_gui.py:30-35`); move this into configuration initialization.
- **Remove shared session globals:** Convert `libs/log/log_controller.py` module-level state into per-session state so viewers and tests cannot interfere with one another.

## 6. Separate Application Logic from the GUI

`rtt_python_gui.py` is over 1,000 lines and combines UI construction, configuration, pattern parsing, data storage, plotting, logging, and connection coordination.

Extract small, independently testable components incrementally:

- `ConfigStore` for validated, atomic configuration loading and saving
- `SeriesExtractor` for pattern generation, validation, and numeric extraction
- `SeriesRepository` for captured values and retention
- `PlotController` for Matplotlib rendering
- Per-session log controller and connection controller classes

The existing separation of RTT acquisition, log processing, and log rendering under `libs/` is a useful foundation; this proposal extends that separation without requiring a full rewrite.

## 7. Test the Real Logic Instead of Simulated Logic

Several configuration tests recreate production behavior instead of calling the application code, so they can pass even when application behavior is broken. One test simulates accepting the legacy list configuration format, while production `_load_config()` rejects anything that is not a dictionary.

The GUI tests also create real windows and real RTT handlers, do not close viewers, and are display- and hardware-dependent. Despite the development guide mentioning GUI event coverage, they do not call `handle_events()`.

After extracting core components, use temporary configuration paths and fake RTT handlers. Recommended test priorities are:

1. RTT chunk and line reassembly with mocked `pylink`
2. Pattern compiler and extraction edge cases
3. Log-controller pause/resume, filter/highlight, clear ordering, and state isolation
4. Connection failure, read failure, disconnect-during-read, and reconnect lifecycle
5. Capture activation and plot-selection state transitions
6. Retention and worker shutdown behavior
7. Direct tests against production configuration methods, including corrupt and legacy files

Keep a small subset of real Tk/J-Link integration tests and mark them separately. Run the other tests headlessly in continuous integration on Linux and Windows.

## 8. Improve Diagnostic UX

High-value usability additions include:

- Visible connection states: connecting, connected, failed, and reconnecting
- Target and probe information
- Actionable connection and asynchronous reader errors
- CSV export for captured series
- A rolling time-window option for plots
- Clear indications when buffering or retention limits discard data
- Hardware-independent demo-mode tests covering these states

## 9. Improve Packaging and Documentation Consistency

There is a documentation mismatch: `docs/DEVELOPMENT.md:96-109` describes `collect_data_files('matplotlib')`, several hidden imports, and extensive exclusions, but the current `rtt_python_gui.spec:3-8` only lists `PIL._tkinter_finder` and four GUI exclusions.

Additional improvements:

- Synchronize the PyInstaller spec and development guide.
- Test source and frozen demo startup in CI.
- Add clean executable smoke tests.
- Separate development/test dependencies from runtime dependencies.
- Add locked or constrained dependencies for reproducible releases.
- Consider `pyproject.toml` with an application entry point and optional test dependencies.
- Reconcile the README's “saved on exit” claim with the actual shutdown implementation.

## Existing Strengths to Preserve

- Hardware-independent demo mode using the same handler interface as real RTT
- Initial separation of acquisition, log processing, and log rendering under `libs/`
- Acquisition and processing outside the main GUI loop, connected by queues
- Useful filtering, highlighting, pause/resume, persistence, plotting, and export features
- Platform-appropriate configuration paths through `platformdirs`
- Existing standalone-build support and bundled demo data

## Suggested Implementation Order

1. RTT line-parsing corruption, pattern crashes, and other quick correctness fixes
2. Connection lifecycle, clean shutdown, and independent activation state
3. Bounded memory, queue backpressure, and incremental rendering
4. Direct tests of production parsing, configuration, and state transitions
5. Incremental modular refactor and headless CI
6. Additional UX, export, plotting, and packaging improvements

This order delivers reliability benefits early while avoiding a risky full rewrite.
