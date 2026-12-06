# Development Guide

## Table of Contents
- [Project Structure](#project-structure)
- [Running from Source](#running-from-source)
- [Demo Mode](#demo-mode)
- [Testing](#testing)
- [Building Executables](#building-executables)
  - [Prerequisites](#prerequisites)
  - [Building](#building)
  - [How It Works](#how-it-works)
  - [Troubleshooting](#troubleshooting)

## Project Structure

```
rtt_python_gui.py           # Compatibility entry point; launches the Qt app
qt_rtt_gui.py               # Maintained PySide6 application entry point
requirements.txt            # Python dependencies
rtt_python_gui.spec         # PyInstaller build spec
debug/
    demo_log.txt           # Demo mode sample log data
libs/
    jlink/
        rtt_handler.py           # Real J-Link RTT handler
        rtt_handler_interface.py # Abstract base class for handlers
        demo_rtt_handler.py      # Demo mode handler (replays demo_log.txt)
    log/
        log_controller.py        # Batched log filtering, highlighting, pausing
        log_view.py              # Legacy Tk log display widget
        series_extractor.py      # Pattern compilation and numeric extraction
    plot/
        series_plot_data.py      # Viewport-aware data reduction
        qt_plot_widget.py        # PySide6 + pyqtgraph chart widget
tests/
    test_config_functionality.py # Config load/save tests
    test_main_functionality.py   # Legacy Tk/J-Link integration tests
    test_log_controller.py       # Batched log processing tests
    test_rtt_handler.py          # Mocked RTT acquisition tests
    test_series_extractor.py     # Pattern parsing tests
    test_series_plot_data.py     # Plot data reduction tests
    test_qt_plot_widget.py       # Qt chart tests (skip without Qt/display)
docs/
    DEVELOPMENT.md               # This file
```

## Running from Source

1. Create a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Linux/macOS
   .venv\Scripts\activate     # Windows
   ```

2. Install application and test dependencies:
   ```bash
   pip install -r requirements-dev.txt
   ```

3. Run the application:
   ```bash
   python qt_rtt_gui.py
   ```

   `python rtt_python_gui.py` is kept as a compatibility entry point and
   launches the same Qt application.

## Demo Mode

Test without hardware by replaying a sample log file:
```bash
python qt_rtt_gui.py --demo-messages
```
The demo handler reads from `debug/demo_log.txt`. Each line is fed into the application as if it came from an RTT connection.

## Testing

Run the test suite:
```bash
python -m pytest tests/ -v
```

The default test suite is headless and covers:
- Atomic config file loading and saving, including legacy formats
- Incremental RTT decoding and connection lifecycle with mocked J-Link
- Batched log processing, filtering, pausing, and bounded retention
- Data-series pattern generation and numeric extraction
- Viewport-aware plot data reduction

The legacy Tk/J-Link integration smoke tests require Tk, a display, and J-Link. Run them explicitly with:
```bash
RTT_GUI_RUN_GUI_TESTS=1 python -m pytest tests/test_main_functionality.py -v
```

## Building Executables

The application can be frozen into a standalone executable using [PyInstaller](https://pyinstaller.org/).

### Prerequisites

Install PyInstaller in your virtual environment:
```bash
pip install pyinstaller
```

### Building

Use the provided spec file:
```bash
pyinstaller rtt_python_gui.spec
```

The executable will be created in the `dist/` directory.

The spec file handles:
- Building the maintained `qt_rtt_gui.py` application
- Bundling `debug/demo_log.txt` for demo mode
- Collecting PySide6 and pyqtgraph through PyInstaller's Qt hooks
- Excluding unused Qt WebEngine/PDF modules and the legacy Tk stack
- Stripping debug symbols (`strip=True`) and UPX compression (`upx=True`) to reduce size

### How It Works

**PyInstaller spec (`rtt_python_gui.spec`):**
- `datas=[('debug/demo_log.txt', 'debug')]` — bundles the demo log file inside the executable
- `excludes` — removes unused Qt WebEngine/PDF modules, matplotlib, and the legacy Tk stack to reduce binary size

**Demo handler path resolution (`libs/jlink/demo_rtt_handler.py`):**
When frozen, PyInstaller extracts bundled files to a temporary directory accessible via `sys._MEIPASS`. The demo handler checks for this:
```python
if getattr(sys, 'frozen', False):
    base_path = sys._MEIPASS
else:
    base_path = os.path.dirname(os.path.abspath(__file__))
    base_path = os.path.join(base_path, '..', '..')
log_path = os.path.join(base_path, 'debug', 'demo_log.txt')
```

**Config file:**
The config file is stored at the platform's user data directory (via `platformdirs`), not inside the app bundle. This works correctly in both source and frozen modes.

### Troubleshooting

**`demo_log.txt not found` when running the frozen binary**
The demo log file must be bundled via the `datas` entry in the spec file. Rebuild with the spec file.

**Qt chart not rendering**
The frozen application needs the PySide6 Qt platform plugin and pyqtgraph modules. Rebuild with `rtt_python_gui.spec`; if your PyInstaller version misses a Qt hook, add the relevant `PySide6.*` modules to `hiddenimports` and verify `QT_QPA_PLATFORM` is not forcing an unavailable display backend.

**Large executable size**
PySide6 and numpy are large libraries. The spec file excludes unused WebEngine/PDF modules and the legacy Tk stack. To reduce further:
- Install UPX (`sudo apt install upx` on Linux, `brew install upx` on macOS) for binary compression
- Add more modules to the `excludes` list in the spec file

**numpy ELF alignment error on Linux**
If you get `libscipy_openblas64_...so: ELF load command address/offset not page-aligned` on Linux, pin numpy to 1.x:
```bash
pip install "numpy<2"
pyinstaller rtt_python_gui.spec
```
