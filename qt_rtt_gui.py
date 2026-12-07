"""PySide6 + pyqtgraph application for RTT logging and live plotting."""

import argparse
import csv
import html
import os
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path

from platformdirs import user_data_dir
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QColor, QTextCursor, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from libs.config_store import ConfigStore
from libs.jlink.demo_rtt_handler import DemoRTTHandler
from libs.jlink.rtt_handler import RTTHandler
from libs.log.log_controller import LogProcessor
from libs.log.series_extractor import compile_pattern, extract_values, generate_pattern
from libs.plot.qt_plot_widget import QtPlotWidget

APP_NAME = "RTT_GUI"
APP_AUTHOR = "SaturnIC"
CONFIG_FILE_NAME = "config.json"
LOG_UPDATE_TIME_INTERVAL_s = 0.1
PLOT_UPDATE_TIME_INTERVAL_s = 0.25
MAX_LOG_ITEMS_PER_BATCH = 2_000
MAX_LOG_LINES_PER_BATCH = 5_000
MAX_LOG_LINES_PER_REFRESH = 5_000
MAX_SERIES_SAMPLES = 100_000
MAX_SERIES_VALUES_SHOWN = 1_000
MAX_LOG_DISPLAY_LINES = 20_000
CONNECT_TIMEOUT_s = 60.0
DISCONNECT_TIMEOUT_s = 8.0

# Grey + green + yellow palette. Neutral grey surfaces (no color tint) with
# crisp 3D bevels: bright top/left and dark bottom/right for raised elements,
# inverted for recessed inputs. Green and yellow are the only accents.
BG = "#343434"
SURFACE = "#484848"
INPUT_BG = "#2A2A2A"
TEXT = "#F0F0F0"
MUTED = "#A6A6A6"
SERIES = "#8BC34A"
ACCENT = "#E6C229"
SUCCESS = "#8BC34A"
DANGER = "#E08A2B"

APP_STYLESHEET = f"""
QMainWindow, QDialog, QWidget {{
    background-color: {BG};
    color: {TEXT};
    font-size: 10pt;
}}
QLabel {{
    background: transparent;
    color: {TEXT};
}}
QFrame#RaisedPanel {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #4E4E4E, stop:1 #3C3C3C);
    border: 1px solid #101010;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-right-color: #1E1E1E;
    border-bottom-color: #1E1E1E;
    border-radius: 0px;
    padding: 5px;
}}
QGroupBox {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #4E4E4E, stop:1 #3C3C3C);
    border: 1px solid #101010;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-right-color: #1E1E1E;
    border-bottom-color: #1E1E1E;
    border-radius: 0px;
    margin-top: 13px;
    padding: 10px 7px 7px 7px;
    font-weight: bold;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: {SERIES};
    background-color: {BG};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QListWidget {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #232323, stop:1 #2E2E2E);
    color: {TEXT};
    border: 1px solid #101010;
    border-top-color: #1A1A1A;
    border-left-color: #1A1A1A;
    border-right-color: #787878;
    border-bottom-color: #787878;
    border-radius: 0px;
    padding: 4px 6px;
    selection-background-color: {ACCENT};
    selection-color: #1A1A1A;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QListWidget:focus {{
    border-color: {ACCENT};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid #1A1A1A;
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
    background-color: #3A3A3A;
}}
QComboBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {ACCENT};
}}
QListWidget::item {{
    padding: 3px 4px;
    border-radius: 0px;
}}
QListWidget::item:selected {{
    background-color: {ACCENT};
    color: #1A1A1A;
}}
QPushButton {{
    color: {TEXT};
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #545454, stop:1 #3E3E3E);
    border: 1px solid #101010;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-right-color: #1E1E1E;
    border-bottom-color: #1E1E1E;
    border-radius: 0px;
    padding: 6px 12px;
    min-height: 20px;
    font-weight: bold;
}}
QPushButton:hover {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #5E5E5E, stop:1 #484848);
    color: {SERIES};
    border-top-color: #9A9A9A;
    border-left-color: #9A9A9A;
    border-right-color: #1E1E1E;
    border-bottom-color: #1E1E1E;
}}
QPushButton:pressed {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #343434, stop:1 #464646);
    border-top-color: #1A1A1A;
    border-left-color: #1A1A1A;
    border-right-color: #787878;
    border-bottom-color: #787878;
    padding-top: 7px;
    padding-left: 13px;
    padding-right: 11px;
    padding-bottom: 5px;
}}
QPushButton:focus {{
    border-color: {ACCENT};
}}
QPushButton:disabled {{
    color: #6E6E6E;
    background-color: #3A3A3A;
    border-top-color: #565656;
    border-left-color: #565656;
    border-right-color: #2A2A2A;
    border-bottom-color: #2A2A2A;
}}
QTabWidget::pane {{
    background-color: #424242;
    border: 1px solid #101010;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-right-color: #1E1E1E;
    border-bottom-color: #1E1E1E;
    border-radius: 0px;
    top: -1px;
}}
QTabBar::tab {{
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                      stop:0 #3E3E3E, stop:1 #303030);
    color: {MUTED};
    border: 1px solid #101010;
    border-top-color: #6E6E6E;
    border-left-color: #6E6E6E;
    border-right-color: #1E1E1E;
    border-bottom-color: #3A3A3A;
    border-top-left-radius: 0px;
    border-top-right-radius: 0px;
    padding: 7px 18px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    color: {SERIES};
    background-color: #484848;
    border-bottom-color: #484848;
    border-top-color: {ACCENT};
    border-left-color: #8A8A8A;
    border-right-color: #1E1E1E;
}}
QTabBar::tab:hover:!selected {{
    background-color: #484848;
    color: {TEXT};
}}
QScrollBar:vertical {{
    background: #2E2E2E;
    width: 13px;
    margin: 0px;
    border: 1px solid #101010;
    border-left-color: #565656;
}}
QScrollBar::handle:vertical {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #5E5E5E, stop:0.5 #7E7E7E, stop:1 #5A5A5A);
    min-height: 24px;
    border: 1px solid #1A1A1A;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-radius: 0px;
}}
QScrollBar:horizontal {{
    background: #2E2E2E;
    height: 13px;
    margin: 0px;
    border: 1px solid #101010;
    border-top-color: #565656;
}}
QScrollBar::handle:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 #5E5E5E, stop:0.5 #7E7E7E, stop:1 #5A5A5A);
    min-width: 24px;
    border: 1px solid #1A1A1A;
    border-top-color: #8A8A8A;
    border-left-color: #8A8A8A;
    border-radius: 0px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: #2A2A2A;
}}
"""


class LogDisplay:
    """QPlainTextEdit-backed display with bounded retention and highlighting."""

    def __init__(self):
        self.widget = QPlainTextEdit()
        self.widget.setReadOnly(True)
        self.widget.setMaximumBlockCount(MAX_LOG_DISPLAY_LINES)
        self.widget.setStyleSheet("font-family: Consolas, monospace; font-size: 10pt;")

    def clear(self):
        self.widget.clear()

    def display_log_update(self, update_info):
        highlighted_text_list = update_info["highlighted_text_list"]
        if not update_info["append"]:
            self.clear()
        if not highlighted_text_list:
            return

        document = self.widget.document()
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.End)
        start_block = cursor.blockNumber()
        text = "\n".join(text for text, _ in highlighted_text_list)
        cursor.insertText(text + "\n")

        highlight = QTextCharFormat()
        highlight.setBackground(QColor("#3E5A28"))
        highlight.setForeground(QColor("#C8F098"))
        for offset, (_, is_highlighted) in enumerate(highlighted_text_list):
            if not is_highlighted:
                continue
            selection_cursor = QTextCursor(document)
            selection_cursor.setPosition(document.findBlockByNumber(start_block + offset).position())
            selection_cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            selection_cursor.setCharFormat(highlight)

        self.widget.verticalScrollBar().setValue(self.widget.verticalScrollBar().maximum())


class QtRTTViewer(QMainWindow):
    def __init__(self, demo=False):
        super().__init__()
        self.demo = demo
        self.setWindowTitle("ARM Cortex RTT GUI")
        self.resize(1280, 820)
        self.setStyleSheet(APP_STYLESHEET)

        self._rtt_handler = DemoRTTHandler(None) if demo else RTTHandler(None)
        self.supported_mcu_list = self._rtt_handler.get_supported_mcus()
        self._config_file_path = Path(user_data_dir(APP_NAME, APP_AUTHOR)) / CONFIG_FILE_NAME
        config = self._load_config()
        self.mcu_history = config.get("mcu_history", [])
        self.last_interface = config.get("last_interface", "SWD")
        self.data_series = []
        self._series_patterns = {}
        for series in config.get("data_series", []):
            try:
                self._series_patterns[series["name"]] = compile_pattern(series["pattern"])
                self.data_series.append({"name": series["name"], "pattern": series["pattern"]})
            except (KeyError, TypeError, ValueError):
                continue

        self.active_series_names = [series["name"] for series in self.data_series]
        self.selected_plot_series = ["", "", ""]
        self.selected_series_for_view = ""
        self.series_data = {}
        self._series_lock = threading.RLock()
        self._last_plot_data_lengths = {}
        self._last_series_values_content = ""
        self._lines_received_count = 0
        self._last_stats_refresh_time = time.time()
        self._last_stats_line_count = 0
        self._last_acquisition_stats_text = ""
        self._last_plot_refresh_time = 0.0
        self._connection_state = "disconnected"
        self._connection_state_started_at = time.time()
        self._connection_epoch = 0
        self._gui_connected = False
        self._connection_details_text = ""
        self._connect_thread = None
        self._processing_thread = None
        self._stop_processing = threading.Event()
        self.log_processing_input_queue = queue.Queue(maxsize=5_000)
        self.display_output_queue = queue.Queue(maxsize=100)
        self._rtt_handler._log_queue = self.log_processing_input_queue
        self._connection_control_queue = queue.Queue()
        self.log_processor = LogProcessor(max_lines=100_000)
        self.filter_input_string = ""
        self.highlight_input_string = ""
        self.rolling_plot_window = False
        self.plot_window_seconds = 30.0
        self._close_requested = False

        self._build_ui()
        self._update_series_ui()
        self._set_connection_state("disconnected")
        self._timer = QTimer(self)
        self._timer.setInterval(int(LOG_UPDATE_TIME_INTERVAL_s * 1000))
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        connection_panel = QFrame()
        connection_panel.setObjectName("RaisedPanel")
        connection_row = QHBoxLayout(connection_panel)
        connection_row.addWidget(QLabel("MCU:"))
        self.mcu_combo = QComboBox()
        self.mcu_combo.setEditable(True)
        self.mcu_combo.setInsertPolicy(QComboBox.NoInsert)
        self.mcu_combo.setCompleter(QCompleter(self._build_mcu_combo_values(), self.mcu_combo))
        self.mcu_combo.addItems(self._build_mcu_combo_values())
        self.mcu_combo.setCurrentText(self.mcu_history[0] if self.mcu_history else "STM32F427II")
        self.mcu_combo.currentTextChanged.connect(self._on_mcu_text_changed)
        connection_row.addWidget(self.mcu_combo, 1)

        connection_row.addWidget(QLabel("Interface:"))
        self.interface_combo = QComboBox()
        self.interface_combo.addItems(["SWD", "JTAG"])
        self.interface_combo.setCurrentText(self.last_interface)
        connection_row.addWidget(self.interface_combo)

        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet(f"color: {MUTED};")
        connection_row.addWidget(self.stats_label)
        connection_row.addStretch(1)

        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._on_connect_clicked)
        connection_row.addWidget(self.connect_button)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.clicked.connect(self._on_disconnect_clicked)
        connection_row.addWidget(self.disconnect_button)
        self.connection_state_label = QLabel("Disconnected")
        self.connection_state_label.setMinimumWidth(120)
        connection_row.addWidget(self.connection_state_label)
        self.status_dot = QLabel("\u25CF")
        self.status_dot.setStyleSheet(f"color: {MUTED}; font-size: 16px;")
        connection_row.addWidget(self.status_dot)
        root.addWidget(connection_panel)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_log_tab(), "Log")
        self.tabs.addTab(self._build_series_tab(), "Data Series")
        self.tabs.addTab(self._build_plot_tab(), "Plot")

    def _build_log_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.log_display = LogDisplay()
        layout.addWidget(self.log_display.widget, 1)

        controls_panel = QFrame()
        controls_panel.setObjectName("RaisedPanel")
        controls = QHBoxLayout(controls_panel)
        controls.addWidget(QLabel("Filter:"))
        self.filter_input = QLineEdit()
        self.filter_input.textChanged.connect(self._on_filter_changed)
        controls.addWidget(self.filter_input)
        controls.addWidget(QLabel("Highlight:"))
        self.highlight_input = QLineEdit()
        self.highlight_input.textChanged.connect(self._on_highlight_changed)
        controls.addWidget(self.highlight_input)
        controls.addStretch(1)

        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self._on_pause_clicked)
        controls.addWidget(self.pause_button)
        clear_button = QPushButton("Clear")
        clear_button.clicked.connect(self._on_clear_clicked)
        controls.addWidget(clear_button)
        save_button = QPushButton("Save")
        save_button.clicked.connect(self._on_save_clicked)
        controls.addWidget(save_button)
        layout.addWidget(controls_panel)
        return tab

    def _build_series_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        form = QFormLayout()
        self.series_name_input = QLineEdit()
        form.addRow("Name", self.series_name_input)
        self.series_pattern_input = QLineEdit()
        self.series_pattern_input.setPlaceholderText("<N> captures a number; * matches anything")
        form.addRow("Pattern", self.series_pattern_input)
        layout.addLayout(form)

        actions = QHBoxLayout()
        add_button = QPushButton("Add")
        add_button.clicked.connect(self._on_add_series)
        actions.addWidget(add_button)
        update_button = QPushButton("Update")
        update_button.clicked.connect(self._on_update_series)
        actions.addWidget(update_button)
        remove_button = QPushButton("Remove")
        remove_button.clicked.connect(self._on_remove_series)
        actions.addWidget(remove_button)
        help_button = QPushButton("Pattern Help")
        help_button.clicked.connect(self._on_pattern_help)
        actions.addWidget(help_button)
        generator_button = QPushButton("Pattern Generator")
        generator_button.clicked.connect(self._on_pattern_generator)
        actions.addWidget(generator_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        columns = QHBoxLayout()
        defined_box = QGroupBox("Defined Series")
        defined_layout = QVBoxLayout(defined_box)
        self.defined_list = QListWidget()
        self.defined_list.itemSelectionChanged.connect(self._on_defined_selection_changed)
        defined_layout.addWidget(self.defined_list)
        columns.addWidget(defined_box, 2)

        activate_layout = QVBoxLayout()
        activate_layout.addStretch(1)
        activate_button = QPushButton("Activate \u25B6")
        activate_button.clicked.connect(self._on_activate_series)
        activate_layout.addWidget(activate_button)
        deactivate_button = QPushButton("\u25C4 Deactivate")
        deactivate_button.clicked.connect(self._on_deactivate_series)
        activate_layout.addWidget(deactivate_button)
        activate_layout.addStretch(1)
        columns.addLayout(activate_layout)

        active_box = QGroupBox("Active")
        active_layout = QVBoxLayout(active_box)
        self.active_list = QListWidget()
        self.active_list.itemSelectionChanged.connect(self._on_active_selection_changed)
        active_layout.addWidget(self.active_list)
        columns.addWidget(active_box, 2)
        layout.addLayout(columns, 1)

        values_header = QHBoxLayout()
        values_header.addWidget(QLabel("Recorded Values"))
        values_header.addStretch(1)
        export_button = QPushButton("Export CSV")
        export_button.clicked.connect(self._on_export_csv)
        values_header.addWidget(export_button)
        clear_data_button = QPushButton("Clear Data")
        clear_data_button.clicked.connect(self._on_clear_data)
        values_header.addWidget(clear_data_button)
        layout.addLayout(values_header)

        self.series_values_display = QPlainTextEdit()
        self.series_values_display.setReadOnly(True)
        self.series_values_display.setMaximumBlockCount(2_000)
        layout.addWidget(self.series_values_display, 1)
        return tab

    def _build_plot_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        controls_panel = QFrame()
        controls_panel.setObjectName("RaisedPanel")
        controls = QHBoxLayout(controls_panel)
        self.plot_combo = []
        for index in range(3):
            controls.addWidget(QLabel(f"Series {index + 1}:"))
            combo = QComboBox()
            combo.addItem("\u2014")
            combo.currentIndexChanged.connect(self._on_plot_series_changed)
            self.plot_combo.append(combo)
            controls.addWidget(combo)

        self.separate_axes_check = QCheckBox("Separate Y-axes")
        self.separate_axes_check.setChecked(True)
        self.separate_axes_check.toggled.connect(self._on_plot_options_changed)
        controls.addWidget(self.separate_axes_check)

        self.rolling_check = QCheckBox("Rolling Window (s):")
        self.rolling_check.toggled.connect(self._on_plot_options_changed)
        controls.addWidget(self.rolling_check)
        self.window_input = QLineEdit("30")
        self.window_input.setMaximumWidth(60)
        self.window_input.setEnabled(False)
        self.window_input.editingFinished.connect(self._on_plot_options_changed)
        controls.addWidget(self.window_input)

        home_button = QPushButton("Home")
        home_button.clicked.connect(self._on_plot_home)
        controls.addWidget(home_button)
        controls.addStretch(1)
        layout.addWidget(controls_panel)

        self.plot_widget = QtPlotWidget()
        layout.addWidget(self.plot_widget, 1)
        return tab

    def _build_mcu_combo_values(self):
        values = []
        if self.mcu_history:
            values.append("--- Last used ---")
            values.extend(self.mcu_history)
        values.append("--- All ---")
        values.extend(self.supported_mcu_list)
        return values

    def _load_config(self):
        try:
            return ConfigStore(self._config_file_path).load()
        except (OSError, ValueError) as error:
            print(f"Failed to load configuration: {error}")
            return ConfigStore.defaults()

    def _save_config(self):
        config = {
            "mcu_history": self.mcu_history,
            "last_interface": self.last_interface,
            "data_series": self.data_series,
        }
        try:
            ConfigStore(self._config_file_path).save(config)
        except (OSError, TypeError, ValueError) as error:
            if self._close_requested:
                print(f"Failed to save configuration: {error}")
            else:
                QMessageBox.critical(self, "Configuration", f"Failed to save configuration: {error}")

    def _update_mcu_history(self, mcu):
        if mcu in self.supported_mcu_list:
            if mcu in self.mcu_history:
                self.mcu_history.remove(mcu)
            self.mcu_history.insert(0, mcu)
            self.mcu_history = self.mcu_history[:10]
            self._save_config()

    def _update_mcu_combo(self):
        current = self.mcu_combo.currentText()
        self.mcu_combo.blockSignals(True)
        self.mcu_combo.clear()
        self.mcu_combo.addItems(self._build_mcu_combo_values())
        self.mcu_combo.setCurrentText(current)
        self.mcu_combo.blockSignals(False)

    def _on_mcu_text_changed(self, text):
        if text in self.supported_mcu_list:
            return
        self.mcu_combo.blockSignals(True)
        values = self._build_mcu_combo_values() if not text else [
            mcu for mcu in self.supported_mcu_list if text.upper() in mcu.upper()
        ]
        self.mcu_combo.clear()
        self.mcu_combo.addItems(values)
        self.mcu_combo.setCurrentText(text)
        self.mcu_combo.blockSignals(False)

    def _on_filter_changed(self, text):
        self.filter_input_string = text
        self.log_processing_input_queue.put({"filter_string": text.lower()})

    def _on_highlight_changed(self, text):
        self.highlight_input_string = text
        self.log_processing_input_queue.put({"highlight_string": text.lower()})

    def _on_pause_clicked(self):
        paused = self.pause_button.text() == "Pause"
        self.pause_button.setText("Unpause" if paused else "Pause")
        self.log_processing_input_queue.put({"pause_string": "Unpause" if paused else "Pause"})

    def _on_clear_clicked(self):
        self.log_processing_input_queue.put({"clear": True})
        self._clear_series_data()

    def _on_save_clicked(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save log", "", "Text files (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as log_file:
                log_file.writelines(line + "\n" for line in self.log_processor.raw_lines())
        except OSError as error:
            QMessageBox.critical(self, "Save log", f"Failed to save log: {error}")

    def _on_clear_data(self):
        self._clear_series_data()

    def _clear_series_data(self):
        with self._series_lock:
            self.series_data = {}
            self._last_plot_data_lengths = {}
        self.series_values_display.clear()
        self._last_series_values_content = ""
        self.plot_widget.update_series({}, self.selected_plot_series, self.separate_axes_check.isChecked(),
                                       self._rolling_window_seconds())

    def _on_export_csv(self):
        with self._series_lock:
            snapshot = {name: list(values) for name, values in self.series_data.items() if values}
        if not snapshot:
            QMessageBox.information(self, "Export CSV", "No recorded series values to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export data series", "", "CSV files (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as csv_file:
                writer = csv.writer(csv_file)
                writer.writerow(["series", "capture_index", "timestamp_s", "relative_time_s", "value"])
                for name, samples in snapshot.items():
                    start_time = samples[0][0]
                    for timestamp, value, capture_index in samples:
                        writer.writerow([name, capture_index, f"{timestamp:.6f}",
                                         f"{timestamp - start_time:.6f}", value])
        except OSError as error:
            QMessageBox.critical(self, "Export CSV", f"Failed to export CSV: {error}")

    def _on_add_series(self):
        name = self.series_name_input.text().strip()
        pattern = self.series_pattern_input.text().strip()
        if not name or not pattern:
            QMessageBox.warning(self, "Data Series", "Please enter both a name and a pattern.")
            return
        if any(series["name"] == name for series in self.data_series):
            QMessageBox.warning(self, "Data Series", "A series with this name already exists.")
            return
        try:
            compiled = compile_pattern(pattern)
        except ValueError as error:
            QMessageBox.critical(self, "Data Series", str(error))
            return
        with self._series_lock:
            self.data_series.append({"name": name, "pattern": pattern})
            self._series_patterns[name] = compiled
            self.active_series_names.append(name)
        self._update_series_ui()
        self.series_name_input.clear()
        self.series_pattern_input.clear()
        self._save_config()

    def _on_update_series(self):
        if not self.defined_list.currentItem():
            QMessageBox.warning(self, "Data Series", "Select a series from Defined Series first.")
            return
        index = self.defined_list.currentRow()
        name = self.series_name_input.text().strip()
        pattern = self.series_pattern_input.text().strip()
        if not name or not pattern:
            QMessageBox.warning(self, "Data Series", "Please enter both a name and a pattern.")
            return
        old_name = self.data_series[index]["name"]
        if any(series["name"] == name for series in self.data_series if series["name"] != old_name):
            QMessageBox.warning(self, "Data Series", "A series with this name already exists.")
            return
        try:
            compiled = compile_pattern(pattern)
        except ValueError as error:
            QMessageBox.critical(self, "Data Series", str(error))
            return
        with self._series_lock:
            self.data_series[index] = {"name": name, "pattern": pattern}
            self._series_patterns.pop(old_name, None)
            self._series_patterns[name] = compiled
            if old_name in self.active_series_names:
                self.active_series_names[self.active_series_names.index(old_name)] = name
            if old_name in self.series_data:
                self.series_data[name] = self.series_data.pop(old_name)
            self.selected_plot_series = [name if selected == old_name else selected
                                         for selected in self.selected_plot_series]
            if self.selected_series_for_view == old_name:
                self.selected_series_for_view = name
        self._update_series_ui()
        self._save_config()

    def _on_remove_series(self):
        if not self.defined_list.currentItem():
            QMessageBox.warning(self, "Data Series", "Please select a series to remove.")
            return
        index = self.defined_list.currentRow()
        with self._series_lock:
            removed = self.data_series.pop(index)
            name = removed["name"]
            self.active_series_names = [item for item in self.active_series_names if item != name]
            self.series_data.pop(name, None)
            self._series_patterns.pop(name, None)
            self.selected_plot_series = ["" if selected == name else selected
                                         for selected in self.selected_plot_series]
            if self.selected_series_for_view == name:
                self.selected_series_for_view = ""
        self._update_series_ui()
        self._save_config()

    def _on_pattern_help(self):
        QMessageBox.information(
            self,
            "Pattern Help",
            "Patterns extract numeric values from log lines.\n\n"
            "<N> captures a signed integer, decimal, or scientific number.\n"
            "* matches any text.\n\n"
            "Example: ADC value: <N> V",
        )

    def _on_pattern_generator(self):
        sample, ok = self._prompt_text("Pattern Generator", "Sample log line:")
        if not ok or not sample.strip():
            return
        number, ok = self._prompt_text("Pattern Generator", "Number to capture:")
        if not ok or not number.strip():
            return
        pattern = generate_pattern(sample.strip(), number.strip())
        if pattern:
            self.series_pattern_input.setText(pattern)
        else:
            QMessageBox.warning(self, "Pattern Generator", f'Number "{number}" not found in the line.')

    def _prompt_text(self, title, label):
        from PySide6.QtWidgets import QInputDialog
        return QInputDialog.getText(self, title, label)

    def _on_defined_selection_changed(self):
        index = self.defined_list.currentRow()
        if index < 0 or index >= len(self.data_series):
            return
        series = self.data_series[index]
        self.selected_series_for_view = series["name"]
        self.series_name_input.setText(series["name"])
        self.series_pattern_input.setText(series["pattern"])
        self._update_series_values_view()

    def _on_active_selection_changed(self):
        index = self.active_list.currentRow()
        if 0 <= index < len(self.active_series_names):
            self.selected_series_for_view = self.active_series_names[index]
            self._update_series_values_view()

    def _on_activate_series(self):
        index = self.defined_list.currentRow()
        if index < 0:
            return
        name = self.data_series[index]["name"]
        with self._series_lock:
            if name not in self.active_series_names:
                self.active_series_names.append(name)
        self._update_series_ui()

    def _on_deactivate_series(self):
        indexes = sorted({item.row() for item in self.active_list.selectedItems()}, reverse=True)
        with self._series_lock:
            for index in indexes:
                if index < len(self.active_series_names):
                    self.active_series_names.pop(index)
        self._update_series_ui()

    def _update_series_ui(self):
        self.defined_list.blockSignals(True)
        self.active_list.blockSignals(True)
        self.defined_list.clear()
        self.active_list.clear()
        for series in self.data_series:
            self.defined_list.addItem(f"{series['name']}: {series['pattern']}")
        for name in self.active_series_names:
            self.active_list.addItem(name)
        self.defined_list.blockSignals(False)
        self.active_list.blockSignals(False)

        selected = list(self.selected_plot_series)
        for combo, name in zip(self.plot_combo, selected):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("\u2014")
            combo.addItems([series["name"] for series in self.data_series])
            combo.setCurrentText(name or "\u2014")
            combo.blockSignals(False)
        self._update_series_values_view()

    def _update_series_values_view(self):
        if not self.selected_series_for_view:
            self.series_values_display.clear()
            return
        data = self._series_snapshot(self.selected_series_for_view)
        if not data:
            self.series_values_display.setPlainText("No recorded values yet.")
            return
        visible = data[-MAX_SERIES_VALUES_SHOWN:]
        start_time = visible[0][0]
        lines = [
            f"Series: {self.selected_series_for_view}",
            f"Retained values: {len(data)} (maximum {MAX_SERIES_SAMPLES})",
            f"Showing latest {len(visible)} values",
            "-" * 60,
        ]
        lines.extend(f"{entry[0] - start_time:>10.3f}s  {entry[1]:>15.3f}" for entry in visible)
        content = "\n".join(lines)
        if content != self._last_series_values_content:
            self.series_values_display.setPlainText(content)
            self._last_series_values_content = content

    def _on_plot_series_changed(self):
        self.selected_plot_series = [
            "" if combo.currentText() == "\u2014" else combo.currentText()
            for combo in self.plot_combo
        ]
        self._last_plot_data_lengths = {}
        self._update_plot()

    def _on_plot_options_changed(self):
        self.rolling_plot_window = self.rolling_check.isChecked()
        self.window_input.setEnabled(self.rolling_plot_window)
        try:
            window = float(self.window_input.text())
            if window > 0:
                self.plot_window_seconds = window
        except ValueError:
            pass
        self._update_plot()

    def _on_plot_home(self):
        self.plot_widget.home_view()
        self._update_plot()

    def _rolling_window_seconds(self):
        return self.plot_window_seconds if self.rolling_plot_window else None

    def _series_snapshot(self, name):
        with self._series_lock:
            return list(self.series_data.get(name, ()))

    def _series_payload(self):
        payload = {}
        with self._series_lock:
            for name in self.selected_plot_series:
                if name:
                    payload[name] = list(self.series_data.get(name, ()))
        return payload

    def _update_plot(self):
        payload = self._series_payload()
        self.plot_widget.update_series(
            payload,
            self.selected_plot_series,
            separate_y_axes=self.separate_axes_check.isChecked(),
            rolling_window_seconds=self._rolling_window_seconds(),
        )

    def _connect_in_background(self, mcu_name, interface, epoch):
        try:
            connected = self._rtt_handler.connect(mcu_name, interface=interface)
        except Exception as error:
            self._connection_control_queue.put({"connect_error": str(error), "epoch": epoch})
            return
        if connected:
            self._connection_control_queue.put({
                "connected": True,
                "mcu_name": mcu_name,
                "connection_info": self._rtt_handler.get_connection_info(),
                "epoch": epoch,
            })
        else:
            self._connection_control_queue.put({"connect_error": "Connection was not established.", "epoch": epoch})

    def _disconnect_in_background(self, epoch):
        try:
            self._rtt_handler.disconnect()
        finally:
            self._connection_control_queue.put({"disconnected": True, "epoch": epoch})

    def _on_connect_clicked(self):
        mcu = self.mcu_combo.currentText()
        interface = self.interface_combo.currentText()
        self.last_interface = interface
        self._save_config()
        self._connection_epoch += 1
        self._set_connection_state("connecting")
        self._connect_thread = threading.Thread(
            target=self._connect_in_background,
            args=(mcu, interface, self._connection_epoch),
            name="jlink-connect",
            daemon=True,
        )
        self._connect_thread.start()

    def _on_disconnect_clicked(self):
        self._connection_epoch += 1
        self._set_connection_state("disconnecting")
        threading.Thread(
            target=self._disconnect_in_background,
            args=(self._connection_epoch,),
            name="jlink-disconnect",
            daemon=True,
        ).start()

    def _set_connection_state(self, state):
        self._connection_state = state
        self._connection_state_started_at = time.time()
        self._gui_connected = state == "connected"
        labels = {
            "connected": ("Connected", SUCCESS),
            "connecting": ("Connecting...", ACCENT),
            "disconnecting": ("Disconnecting...", ACCENT),
            "disconnected": ("Disconnected", MUTED),
        }
        label, color = labels[state]
        self.connection_state_label.setText(label)
        self.connection_state_label.setStyleSheet(f"color: {color};")
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 16px;")
        self.connect_button.setEnabled(state == "disconnected")
        self.disconnect_button.setEnabled(state == "connected")
        tooltip = self._connection_details_text if state == "connected" else ""
        self.status_dot.setToolTip(tooltip)
        self.connection_state_label.setToolTip(tooltip)

    def _poll_connection_control_queue(self):
        while True:
            try:
                message = self._connection_control_queue.get_nowait()
            except queue.Empty:
                return
            if message.get("epoch") != self._connection_epoch:
                # Stale result from an abandoned connect/disconnect; ignore it so
                # it cannot clobber a newer operation's state.
                continue
            if message.get("connected"):
                self._update_mcu_history(message.get("mcu_name", self.mcu_combo.currentText()))
                info = message.get("connection_info") or {}
                labels = [("Target", "target"), ("Probe", "probe"),
                          ("Serial", "serial_number"), ("Firmware", "firmware")]
                self._connection_details_text = "\n".join(
                    f"{label}: {info[key]}" for label, key in labels if info.get(key)
                )
                self._set_connection_state("connected")
            elif message.get("disconnected"):
                self._connection_details_text = ""
                self._set_connection_state("disconnected")
            elif "connect_error" in message:
                self._set_connection_state("disconnected")
                QMessageBox.critical(self, "Connection", message["connect_error"])

    def _log_processing_thread(self):
        while not self._stop_processing.is_set():
            try:
                first_item = self.log_processing_input_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            items = [first_item]
            line_count = len(first_item.get("lines", ())) + bool(first_item.get("line"))
            clear_requested = bool(first_item.get("clear"))
            while (not clear_requested and len(items) < MAX_LOG_ITEMS_PER_BATCH
                   and line_count < MAX_LOG_LINES_PER_BATCH):
                try:
                    item = self.log_processing_input_queue.get_nowait()
                except queue.Empty:
                    break
                items.append(item)
                line_count += len(item.get("lines", ())) + bool(item.get("line"))
                clear_requested = bool(item.get("clear"))

            lines = []
            filter_string = highlight_string = pause_string = None
            for item in items:
                if item.get("line"):
                    lines.append(item["line"])
                lines.extend(item.get("lines", ()))
                if "filter_string" in item:
                    filter_string = item["filter_string"]
                if "highlight_string" in item:
                    highlight_string = item["highlight_string"]
                if "pause_string" in item:
                    pause_string = item["pause_string"]

            self._lines_received_count += len(lines)
            self._extract_plot_data_batch(lines)
            update_info = self.log_processor.process_batch(
                lines,
                filter_string=filter_string,
                highlight_string=highlight_string,
                pause_string=pause_string,
            )
            if update_info["highlighted_text_list"] or not update_info["append"]:
                self.display_output_queue.put(update_info)
            if clear_requested:
                self.display_output_queue.put(self.log_processor.process_batch(clear=True))

    def _extract_plot_data_batch(self, lines):
        with self._series_lock:
            active_patterns = [
                (name, self._series_patterns[name])
                for name in self.active_series_names
                if name in self._series_patterns
            ]
            if not active_patterns:
                return
            for line in lines:
                timestamp = time.time()
                for name, pattern in active_patterns:
                    values = extract_values(pattern, line)
                    if values:
                        samples = self.series_data.setdefault(
                            name, deque(maxlen=MAX_SERIES_SAMPLES)
                        )
                        for capture_index, value in enumerate(values, start=1):
                            samples.append((timestamp, value, capture_index))

    def _process_display_output_queue(self):
        highlighted_log_lines = []
        append = True
        received = False
        while len(highlighted_log_lines) < MAX_LOG_LINES_PER_REFRESH:
            try:
                update_info = self.display_output_queue.get_nowait()
            except queue.Empty:
                break
            received = True
            if not update_info["append"]:
                highlighted_log_lines = []
            append = update_info["append"]
            highlighted_log_lines.extend(update_info["highlighted_text_list"])
        if received:
            self.log_display.display_log_update({
                # The loop may include one final batch after crossing the
                # refresh threshold. Render it whole instead of discarding its
                # remaining lines.
                "highlighted_text_list": highlighted_log_lines,
                "append": append,
            })

    def _update_acquisition_stats(self):
        now = time.time()
        elapsed = now - self._last_stats_refresh_time
        if elapsed < 0.5:
            return
        rate = (self._lines_received_count - self._last_stats_line_count) / elapsed
        self._last_stats_refresh_time = now
        self._last_stats_line_count = self._lines_received_count
        text = f"{rate:,.0f} lines/s | input backlog {self.log_processing_input_queue.qsize()} batches"
        if text != self._last_acquisition_stats_text:
            self.stats_label.setText(text)
            self._last_acquisition_stats_text = text

    def _on_tick(self):
        self._poll_connection_control_queue()
        self._process_display_output_queue()
        self._update_acquisition_stats()

        current_time = time.time()
        if self.selected_series_for_view:
            self._update_series_values_view()

        plot_series = [name for name in self.selected_plot_series if name]
        if plot_series and current_time - self._last_plot_refresh_time >= PLOT_UPDATE_TIME_INTERVAL_s:
            changed = False
            with self._series_lock:
                for name in plot_series:
                    samples = self.series_data.get(name)
                    marker = samples[-1][0] if samples else 0
                    if marker != self._last_plot_data_lengths.get(name, 0):
                        self._last_plot_data_lengths[name] = marker
                        changed = True
            if changed:
                self._last_plot_refresh_time = current_time
                self._update_plot()

        if self._gui_connected and not self._rtt_handler.is_connected:
            self._set_connection_state("disconnected")

        # Recover from a connect/disconnect that never completes (e.g. a J-Link
        # call that hangs) so the connection controls never stay locked up.
        if self._connection_state in ("connecting", "disconnecting"):
            timeout = (
                DISCONNECT_TIMEOUT_s
                if self._connection_state == "disconnecting"
                else CONNECT_TIMEOUT_s
            )
            if time.time() - self._connection_state_started_at > timeout:
                self._connection_details_text = ""
                self._set_connection_state("disconnected")

    def start(self):
        self._processing_thread = threading.Thread(
            target=self._log_processing_thread,
            name="log-processing",
            daemon=True,
        )
        self._processing_thread.start()
        self.show()

    def closeEvent(self, event):
        if self._close_requested:
            event.accept()
            return
        self._close_requested = True
        self._stop_processing.set()
        # Run the native disconnect off the GUI thread: a J-Link call that hangs
        # must not freeze the window on close.
        threading.Thread(
            target=self._rtt_handler.disconnect,
            name="jlink-close-disconnect",
            daemon=True,
        ).start()
        if self._processing_thread and self._processing_thread.is_alive():
            self._processing_thread.join(timeout=2)
        self._save_config()
        event.accept()


def main():
    parser = argparse.ArgumentParser(description="RTT GUI")
    parser.add_argument("--demo-messages", action="store_true",
                        help="Enable demo mode with sample log messages")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("ARM Cortex RTT GUI")
    viewer = QtRTTViewer(demo=args.demo_messages)
    viewer.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
