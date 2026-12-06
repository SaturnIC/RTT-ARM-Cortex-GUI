# Release Process

This document describes how to test, build, and verify a release of the RTT
ARM Cortex SWD/JTAG Logging GUI.

Release artifacts are standalone executables built with PyInstaller from
`rtt_python_gui.spec` and attached to GitHub Releases. The project is **not**
published to PyPI; `pyproject.toml` exists for metadata and tooling only and
declares no console entry point (the app is started with
`python qt_rtt_gui.py`).

## Versioning and metadata

- Update `version` in `pyproject.toml` when cutting a release.
- Keep the `dependencies` list in `pyproject.toml` in sync with
  `requirements.txt` (they must stay identical apart from formatting).
- The Qt chart stack uses PySide6 (LGPLv3/commercial Qt licensing) and
  pyqtgraph (MIT). Review Qt's LGPL obligations when distributing frozen
  executables, especially the bundled Qt libraries and source/relinking
  notices.

## 1. Source test (headless, always run)

The default test suite is headless: it requires neither Tk, a display, nor
J-Link hardware.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pytest
```

This runs `tests/test_config_functionality.py`, `tests/test_log_controller.py`,
`tests/test_rtt_handler.py`, `tests/test_series_extractor.py`,
`tests/test_series_plot_data.py`, and `tests/test_qt_plot_widget.py` (the Qt
chart tests skip when no display is available). A quick
syntax check of all sources is also worth running (CI does this):

```bash
python -m compileall -q -f rtt_python_gui.py libs tests
```

## 2. GUI / J-Link integration test (opt-in)

`tests/test_main_functionality.py` is skipped unless explicitly enabled. It
needs Tk, a graphical display, and (for the hardware paths) a J-Link probe:

```bash
RTT_GUI_RUN_GUI_TESTS=1 python -m pytest tests/test_main_functionality.py -v
```

Leave `RTT_GUI_RUN_GUI_TESTS` unset for everything else — CI pins it to `0`
so the GUI tests can never be triggered accidentally there.

## 3. Reproducible dependencies

`requirements.txt` and `requirements-dev.txt` declare the dependency ranges
and remain the source of truth. `requirements-lock.txt` is a verified
`pip freeze` snapshot (captured on Linux/x86_64, CPython 3.12.3) of a full
working environment — runtime, test, and all transitive dependencies.

For release builds, install with the lock applied as a constraints file:

```bash
python -m pip install -r requirements-dev.txt -c requirements-lock.txt
python -m pip install pyinstaller -c requirements-lock.txt
```

Notes:

- The lock is **not** hash-pinned and is **not** a cross-platform lock:
  `requirements.txt` pins `numpy<2` on Linux only (PyInstaller ELF alignment
  workaround), so a freeze taken on Linux differs from one taken on Windows.
  PyInstaller also has platform-specific transitive dependencies (e.g.
  `pefile`/`pywin32-ctypes` on Windows) that are not listed in the Linux
  snapshot. Re-generate it on the platform and Python version you release
  from.
- To regenerate after changing `requirements*.txt`:

  ```bash
  python3.12 -m venv /tmp/rtt-lock
  /tmp/rtt-lock/bin/python -m pip install --upgrade pip
  /tmp/rtt-lock/bin/python -m pip install -r requirements-dev.txt pyinstaller
  /tmp/rtt-lock/bin/python -m pip freeze --exclude-editable > requirements-lock.txt
  ```

  Run the test suite in that environment before committing the new snapshot.
- CI installs `requirements-dev.txt` **without** the constraints on purpose,
  so breakage from new upstream releases is caught early.

## 4. PyInstaller build

```bash
python -m pip install -r requirements.txt pyinstaller
pyinstaller rtt_python_gui.spec
```

The executable is written to `dist/rtt_python_gui` (Linux) or
`dist\rtt_python_gui.exe` (Windows). The spec builds `qt_rtt_gui.py`, bundles
`debug/demo_log.txt` (demo mode data), excludes unused Qt WebEngine/PDF modules
and the legacy Tk stack, and enables `strip`/`upx` for size reduction.

Build environment notes:

- The Python used for freezing must include PySide6 and pyqtgraph.
- **Linux:** keep `numpy<2` installed (see above). Install
  `sudo apt install upx` if you want UPX compression; PyInstaller silently
  skips UPX when it is not installed.
- **Windows:** `strip=True` in the spec is ignored by PyInstaller on Windows;
  this is expected.
- **Supported Python versions:** 3.10–3.12 (CI's matrix). Python 3.13 is
  currently excluded because the Linux `numpy<2` pin has no cp313 wheels.

## 5. Release checks

1. Headless suite green: `python -m pytest` (GUI/J-Link module skipped).
2. Opt-in GUI test run on a machine with a display (and J-Link for the
   hardware paths): `RTT_GUI_RUN_GUI_TESTS=1 python -m pytest tests/test_main_functionality.py -v`.
3. Frozen build succeeds from `rtt_python_gui.spec` on each target OS.
4. Smoke-test the frozen binary on Linux (CLI parsing and all module imports
   must work before any window is created):

   ```bash
   ./dist/rtt_python_gui --help    # prints usage and exits 0
   ```

   On Windows the build is windowed (`console=False`), so there is no CLI
   output to assert on; check `dist\rtt_python_gui.exe` exists and start it
   manually instead.
5. Manual demo-mode check with a display:

   ```bash
   ./dist/rtt_python_gui --demo-messages
   ```

   The window must open and replay `debug/demo_log.txt` (bundled data) with
   log and plot views working. If it complains the demo log is missing, the
   `datas` entry in the spec is broken — rebuild with the spec file.
6. Sanity-check artifact size (typically 30–40 MB+ due to matplotlib/numpy/
   Pillow). A sudden large jump usually means extra backends or packages got
   collected.
7. Upload `dist/rtt_python_gui` / `dist/rtt_python_gui.exe` to the GitHub
   Release and note the `requirements-lock.txt` snapshot used.

## CI overview

`.github/workflows/ci.yml` runs on pushes and pull requests:

- **Headless tests** on `ubuntu-latest` and `windows-latest` × Python 3.10,
  3.11, 3.12: installs `requirements-dev.txt`, byte-compiles all sources
  (`python -m compileall`), and runs `python -m pytest` with
  `RTT_GUI_RUN_GUI_TESTS=0` and `QT_QPA_PLATFORM=offscreen`, so Qt chart tests
  run headlessly while GUI/J-Link integration tests remain skipped.
- **Packaging smoke** on `ubuntu-latest` and `windows-latest` (Python 3.12):
  verifies the CI Python provides PySide6 and pyqtgraph, builds
  `rtt_python_gui.spec` with PyInstaller, verifies the executable was produced,
  runs `--help` against the frozen binary on Linux, and uploads the executable
  as a workflow artifact (7-day retention).

The workflow does not create releases automatically; publishing executables
remains a manual step per the checklist above.
