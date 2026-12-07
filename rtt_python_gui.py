import csv
if __name__ == '__main__':
    # The maintained application shell is Qt-based; keep the legacy Tk class
    # below importable for compatibility and tests.
    from qt_rtt_gui import main as _qt_main
    raise SystemExit(_qt_main())

import FreeSimpleGUI as sg
import os
import time
import queue
import threading
import argparse
from collections import deque
import matplotlib
matplotlib.rcParams['font.family'] = 'sans-serif'
matplotlib.rcParams['font.sans-serif'] = ['Inter', 'Segoe UI', 'Helvetica Neue', 'DejaVu Sans']
matplotlib.rcParams['mathtext.default'] = 'regular'

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
import libs.log.log_controller as log_controller
from libs.config_store import ConfigStore
from libs.jlink.rtt_handler import RTTHandler
from libs.jlink.demo_rtt_handler import DemoRTTHandler
from libs.log.log_view import LogView
from libs.log.series_extractor import compile_pattern, extract_values, generate_pattern
from libs.plot.series_plot_data import downsample_visible_samples
from platformdirs import user_data_dir
from pathlib import Path
import re

# constants
LOG_UPDATE_TIME_INTERVAL_ms = 100
PLOT_UPDATE_TIME_INTERVAL_ms = 250
MAX_LOG_ITEMS_PER_BATCH = 2_000
MAX_LOG_LINES_PER_BATCH = 5_000
MAX_LOG_LINES_PER_REFRESH = 5_000
MAX_SERIES_SAMPLES = 100_000
MAX_SERIES_VALUES_SHOWN = 1_000

# configure config file path
APP_NAME = "RTT_GUI"
APP_AUTHOR = "SaturnIC"
CONFIG_FILE_NAME = "config.json"
config_file_dir = Path(user_data_dir(APP_NAME, APP_AUTHOR))

class RTTViewer:
    def __init__(self, demo=False):
        self.filter_input_string = ""
        self.highlight_input_string = ""
        self.last_processed_time = time.time()
        self.log_update_time_interval_s = LOG_UPDATE_TIME_INTERVAL_ms / 1000.0

        # Create bounded queues and an explicit processing-worker lifecycle.
        self.log_processing_input_queue = queue.Queue(maxsize=5_000)
        self.display_output_queue = queue.Queue(maxsize=100)
        self._stop_processing = threading.Event()
        self._processing_thread = None
        self._connection_control_queue = queue.Queue()
        self._connect_thread = None
        self._connection_state = 'disconnected'
        self._gui_connected = False
        self._connection_details_text = ''
        self._lines_received_count = 0
        self._last_stats_refresh_time = time.time()
        self._last_stats_line_count = 0
        self._last_acquisition_stats_text = ''
        self._series_lock = threading.RLock()
        self._last_plot_refresh_time = 0.0

        # Initialize RTT Handler
        if demo:
            self._rtt_handler = DemoRTTHandler(self.log_processing_input_queue)
        else:
            self._rtt_handler = RTTHandler(self.log_processing_input_queue)
        self.supported_mcu_list = self._rtt_handler.get_supported_mcus()
        # Load configuration
        self._config_file_path = os.path.join(config_file_dir, CONFIG_FILE_NAME)
        config = self._load_config()
        self.mcu_history = config.get('mcu_history', [])
        self.last_interface = config.get('last_interface', 'SWD')
        self.data_series = []
        self._series_patterns = {}
        for series in config.get('data_series', []):
            try:
                self._series_patterns[series['name']] = compile_pattern(series['pattern'])
                self.data_series.append({'name': series['name'], 'pattern': series['pattern']})
            except (KeyError, TypeError, ValueError, re.error):
                # Ignore malformed/legacy entries while preserving valid ones.
                continue
        # Initialize MCU combo values with history
        # GUI setup
        # Grey + green + yellow palette (matches Qt theme)
        BG = '#343434'
        SURFACE = '#484848'
        TEXT = '#F0F0F0'
        MUTED = '#A6A6A6'
        SETTINGS = '#E6C229'
        BTN_TEXT = '#F0F0F0'
        SERIES = '#8BC34A'
        LABEL = '#C8C8C8'
        ACCENT = '#E6C229'
        SUCCESS = '#8BC34A'
        DANGER = '#E08A2B'
        INPUT_BG = '#2A2A2A'
        BORDER = '#1E1E1E'

        sg.theme('DarkGray13')
        sg.theme_background_color(BG)
        sg.theme_element_background_color(BG)
        sg.theme_text_color(TEXT)
        sg.theme_text_element_background_color(BG)
        sg.theme_input_background_color(INPUT_BG)
        sg.theme_input_text_color(TEXT)
        sg.theme_button_color((BTN_TEXT, SURFACE))
        sg.theme_element_text_color(LABEL)

        FONT = ('Segoe UI', 10, 'bold')
        FONT_BOLD = ('Segoe UI', 10, 'bold')
        FONT_MONO = ('Consolas', 10)
        FONT_MONO_SM = ('Consolas', 9)

        log_tab = [
            [sg.Multiline(size=(80, 20), key='-LOG-', expand_x=True, expand_y=True, font=FONT_MONO)],
            [sg.Text('Filter:', font=FONT, text_color=SERIES), sg.Input(key='-FILTER-', size=(18, 1), enable_events=True, font=FONT),
             sg.Text('Highlight:', font=FONT, text_color=SERIES), sg.Input(key='-HIGHLIGHT-', size=(18, 1), enable_events=True, font=FONT),
             sg.Push(),
             sg.Button('Pause', key='-PAUSE-', font=FONT, button_color=(SERIES, SURFACE)),
             sg.Button('Clear', key='-CLEAR-', font=FONT, button_color=(SERIES, SURFACE)),
             sg.Button('Save', key='-SAVE-', font=FONT, button_color=(SERIES, SURFACE))]
        ]

        data_series_tab = [[sg.Column([
            [sg.Text('Series Configuration', font=FONT_BOLD, text_color=SERIES)],
            [sg.HorizontalSeparator()],
            [sg.Text('Name', font=FONT, text_color=LABEL, size=(8, 1)),
             sg.Input(key='-SERIES_NAME-', size=(25, 1), font=FONT)],
            [sg.Text('Pattern', font=FONT, text_color=LABEL, size=(8, 1)),
             sg.Input(key='-SERIES_PATTERN-', size=(40, 1), font=FONT,
                      tooltip='<N> = captures a number\n*     = matches anything\n\nExample:\n  ADC value: <N>  ->  captures "1234"'),
             sg.Button('?', key='-PATTERN_HELP-', font=FONT, button_color=(BTN_TEXT, SURFACE), size=(2, 1),
                       tooltip='Click for pattern help'),
             sg.Button('Pattern Generator', key='-PICK_PATTERN-', font=FONT, button_color=(BTN_TEXT, SURFACE))],
            [sg.Button('Add', key='-ADD_SERIES-', font=FONT, button_color=(BTN_TEXT, SURFACE)),
             sg.Button('Update', key='-UPDATE_SERIES-', font=FONT, button_color=(BTN_TEXT, SURFACE)),
             sg.Button('Remove', key='-REMOVE_SERIES-', font=FONT, button_color=(DANGER, SURFACE))],
            [sg.HorizontalSeparator()],
            [sg.Column([
                [sg.Text('Defined Series', font=FONT_BOLD, text_color=SERIES)],
                [sg.Listbox(values=[f"{s['name']}: {s['pattern']}" for s in self.data_series],
                            key='-SERIES_LIST-', size=(40, 8), font=FONT_MONO_SM,
                            select_mode=sg.LISTBOX_SELECT_MODE_SINGLE, enable_events=True)]
            ], vertical_alignment='top'),
             sg.Column([
                [sg.Text(' ', font=FONT)],
                [sg.Button('Activate \u25B6', key='-ACTIVATE_SERIES-', font=FONT, button_color=(SUCCESS, SURFACE), size=(10, 1))],
                [sg.Button('\u25C4 Deactivate', key='-DEACTIVATE_SERIES-', font=FONT, button_color=(DANGER, SURFACE), size=(10, 1))],
            ], vertical_alignment='center', element_justification='center'),
             sg.Column([
                [sg.Text('Active', font=FONT_BOLD, text_color=SERIES)],
                [sg.Listbox(values=[s['name'] for s in self.data_series],
                            key='-ACTIVE_SERIES-', size=(25, 8), font=FONT_MONO_SM,
                            select_mode=sg.LISTBOX_SELECT_MODE_EXTENDED, enable_events=True)]
            ], vertical_alignment='top')],
            [sg.HorizontalSeparator()],
            [sg.Text('Recorded Values', font=FONT_BOLD, text_color=SERIES),
             sg.Push(),
             sg.Button('Export CSV', key='-EXPORT_CSV-', font=FONT, button_color=(BTN_TEXT, SURFACE)),
             sg.Button('Clear Data', key='-CLEAR_DATA-', font=FONT, button_color=(DANGER, SURFACE))],
            [sg.Multiline(size=(70, 10), key='-SERIES_VALUES-', expand_x=True, font=FONT_MONO_SM, disabled=True)]
        ], expand_x=True, expand_y=True, pad=(0, (4, 0)))]]

        plot_tab = [[sg.Column([
            [sg.Text('Series 1:', font=FONT, text_color=SERIES), sg.Combo(['—'], default_value='—', key='-PLOT_SERIES_1-', size=(20, 1), enable_events=True, readonly=True, font=FONT),
             sg.Text('Series 2:', font=FONT, text_color=SERIES), sg.Combo(['—'], default_value='—', key='-PLOT_SERIES_2-', size=(20, 1), enable_events=True, readonly=True, font=FONT),
             sg.Text('Series 3:', font=FONT, text_color=SERIES), sg.Combo(['—'], default_value='—', key='-PLOT_SERIES_3-', size=(20, 1), enable_events=True, readonly=True, font=FONT),
             sg.Checkbox('Separate Y-axes', key='-SEPARATE_Y_AXES-', default=True, enable_events=True, font=FONT, text_color=LABEL),
             sg.Checkbox('Rolling Window (s):', key='-ROLLING_WINDOW-', default=False, enable_events=True, font=FONT, text_color=LABEL),
             sg.Input(key='-PLOT_WINDOW_SECONDS-', default_text='30', size=(5, 1), disabled=True, enable_events=True, font=FONT)],
            [sg.Canvas(key='-CANVAS-', size=(800, 600), expand_x=True, expand_y=True)]
        ], expand_x=True, expand_y=True, pad=(0, (4, 0)))]]

        self._layout = [
            [sg.Text('MCU:', font=FONT, text_color=SETTINGS),
             sg.Combo(self._build_mcu_combo_values(),
                      default_value='DEMO_MCU' if demo else 'STM32F427II',
                      key='-MCU-', size=(20, 1), enable_events=True, auto_size_text=False, font=FONT),
             sg.Text('Interface:', font=FONT, text_color=SETTINGS, pad=((15, 0), (0, 0))),
             sg.Combo(['SWD', 'JTAG'], default_value=self.last_interface,
                      key='-INTERFACE-', size=(8, 1), auto_size_text=False, font=FONT),
             sg.Push(),
             sg.Button('Connect', key='-CONNECT-', font=FONT_BOLD, button_color=('#1A1A1A', '#8BC34A'), pad=((5, 5), (0, 0))),
             sg.Button('Disconnect', key='-DISCONNECT-', disabled=True, font=FONT, button_color=('#8A8A8A', '#4A4A4A'), pad=((0, 10), (0, 0))),
             sg.Text('Disconnected', key='-CONNECTION_STATE-', font=FONT, text_color=MUTED, size=(12, 1)),
             sg.Text('\u25CF', key='-STATUS_DOT-', font=('Segoe UI', 12), text_color='#A6A6A6', pad=(0, 0))],
            [sg.Text('', key='-ACQUISITION_STATS-', font=FONT, text_color=MUTED, pad=((5, 5), (0, 0)))],
            [sg.HorizontalSeparator()],
            [sg.TabGroup([
                [sg.Tab('Log', log_tab, key='-LOG_TAB-'),
                 sg.Tab('Data Series', data_series_tab, key='-DATA_SERIES_TAB-'),
                 sg.Tab('Plot', plot_tab, key='-PLOT_TAB-')]
            ], expand_x=True, expand_y=True, font=FONT_BOLD,
               title_color='#A6A6A6', selected_title_color='#8BC34A',
               selected_background_color=SURFACE)]
        ]

        self._window = sg.Window('ARM Cortex RTT GUI', self._layout, finalize=True, resizable=True)

        # Set initial MCU selection to the most recently used MCU if available
        if demo:
            self._window['-MCU-'].update(value='DEMO_MCU')
        elif self.mcu_history:
            self._window['-MCU-'].update(value=self.mcu_history[0])
        else:
            self._window['-MCU-'].update(value='STM32F427II')

        # Set minimum size
        self._window.set_min_size((800, 600))

        # Initialize GUI state
        self._update_gui_status(False)

        self.mcu_filter_string = ''
        self.last_mcu_filter_string = ""
        self.mcu_list_last_update_time = time.time()

        # Bind the <KeyRelease> event to the Combo widget
        self._window['-MCU-'].Widget.bind("<KeyPress>", lambda event: self._window.write_event_value('-MCU-KEYRELEASE-', event))

        # Create LogView instance
        self.log_view = LogView(
            log_widget=self._window['-LOG-'],
            filter_widget=self._window['-FILTER-'],
            highlight_widget=self._window['-HIGHLIGHT-'],
            pause_button=self._window['-PAUSE-'],
            window=self._window
        )

        # Create log handler
        self.log_handler = log_controller.create_log_processor_and_displayer(self.log_view)

        # Plot data
        self.selected_plot_series = ["", "", ""]
        self.active_series_names = [s['name'] for s in self.data_series]
        self.series_data = {}  # Dictionary to store recorded values for each series
        self.selected_series_for_view = ""  # Currently selected series for viewing values
        self._last_series_values_content = ""
        self._last_plot_data_lengths = {}
        self.plot_fig = None
        self.plot_ax = None
        self.plot_axes = []  # List of axes for separate y-axes mode
        self.plot_canvas_agg = None
        self.plot_lines = {}
        self.plot_toolbar = None
        self._plot_view_active = False
        self._plot_view_xlim_abs = None
        self._plot_view_y_limits = []
        self._plot_global_start_time = None
        self._current_plot_xlim = None
        self._suppress_plot_view_callback = False
        self.separate_y_axes = True
        self.rolling_plot_window = False
        self.plot_window_seconds = 30.0

        # Populate series UI with loaded data
        self._update_series_ui()

        # Initialize plot
        self._update_plot()

        self.demo = demo

    def _set_connection_state(self, state):
        self._connection_state = state
        self._gui_connected = state == 'connected'
        state_style = {
            'connected': ('Connected', '#8BC34A'),
            'connecting': ('Connecting...', '#E6C229'),
            'disconnecting': ('Disconnecting...', '#E6C229'),
            'disconnected': ('Disconnected', '#A6A6A6'),
        }
        state_label, state_color = state_style[state]
        self._window['-CONNECTION_STATE-'].update(state_label, text_color=state_color)
        self._window['-STATUS_DOT-'].update(text_color=state_color)
        tooltip_text = self._connection_details_text if state == 'connected' else ''
        self._window['-STATUS_DOT-'].set_tooltip(tooltip_text)
        self._window['-CONNECTION_STATE-'].set_tooltip(tooltip_text)
        self._window['-CONNECT-'].update(disabled=state != 'disconnected')
        self._window['-DISCONNECT-'].update(
            disabled=state != 'connected',
            button_color=('#1A1A1A', '#E08A2B' if state == 'connected' else '#5A5A5A'),
        )

    def _update_gui_status(self, connected):
        self._set_connection_state('connected' if connected else 'disconnected')

    def _connect_in_background(self, mcu_name, interface):
        try:
            connected = self._rtt_handler.connect(mcu_name, interface=interface)
        except Exception as error:
            self._connection_control_queue.put({'connect_error': str(error)})
            return
        if connected:
            self._connection_control_queue.put({
                'connected': True,
                'mcu_name': mcu_name,
                'connection_info': self._rtt_handler.get_connection_info(),
            })
        else:
            self._connection_control_queue.put({'connect_error': 'Connection was not established.'})

    def _disconnect_in_background(self):
        try:
            self._rtt_handler.disconnect()
        finally:
            self._connection_control_queue.put({'disconnected': True})

    def _poll_connection_control_queue(self):
        while True:
            try:
                message = self._connection_control_queue.get_nowait()
            except queue.Empty:
                return
            if message.get('connected'):
                self._update_mcu_history(message.get('mcu_name', self._window['-MCU-'].get()))
                connection_info = message.get('connection_info') or {}
                labels = [('Target', 'target'), ('Probe', 'probe'),
                          ('Serial', 'serial_number'), ('Firmware', 'firmware')]
                self._connection_details_text = '\n'.join(
                    f'{label}: {connection_info[key]}'
                    for label, key in labels
                    if connection_info.get(key)
                )
                self._set_connection_state('connected')
            elif message.get('disconnected'):
                self._connection_details_text = ''
                self._set_connection_state('disconnected')
            elif 'connect_error' in message:
                self._set_connection_state('disconnected')
                sg.popup_error(message['connect_error'])

    def _log_processing_thread(self):
        """Drain RTT input in batches; never sleep while work is available."""
        while not self._stop_processing.is_set():
            try:
                first_item = self.log_processing_input_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            items = [first_item]
            line_count = len(first_item.get('lines', ())) + bool(first_item.get('line'))
            clear_requested = bool(first_item.get('clear'))
            while (not clear_requested and len(items) < MAX_LOG_ITEMS_PER_BATCH
                   and line_count < MAX_LOG_LINES_PER_BATCH):
                try:
                    item = self.log_processing_input_queue.get_nowait()
                except queue.Empty:
                    break
                items.append(item)
                line_count += len(item.get('lines', ())) + bool(item.get('line'))
                clear_requested = bool(item.get('clear'))

            lines = []
            filter_string = None
            highlight_string = None
            pause_string = None
            for item in items:
                if item.get('line'):
                    lines.append(item['line'])
                lines.extend(item.get('lines', ()))
                if 'filter_string' in item:
                    filter_string = item['filter_string']
                if 'highlight_string' in item:
                    highlight_string = item['highlight_string']
                if 'pause_string' in item:
                    pause_string = item['pause_string']

            self._lines_received_count += len(lines)
            if not clear_requested:
                self._extract_plot_data_batch(lines)

            update_info = self.log_handler['process_batch'](
                lines,
                filter_string=filter_string,
                highlight_string=highlight_string,
                pause_string=pause_string,
            )
            if update_info['highlighted_text_list'] or not update_info['append']:
                self.display_output_queue.put(update_info)
            if clear_requested:
                self.display_output_queue.put(self.log_handler['process_batch'](clear=True))

    def _process_display_output_queue(self):
        """Coalesce worker updates into one Tk insertion per GUI refresh."""
        highlighted_log_lines = []
        append = True
        received_update = False
        while len(highlighted_log_lines) < MAX_LOG_LINES_PER_REFRESH:
            try:
                update_info = self.display_output_queue.get_nowait()
            except queue.Empty:
                break
            received_update = True
            if not update_info['append']:
                # A reset invalidates every previously queued append before it.
                highlighted_log_lines = []
            append = update_info['append']
            highlighted_log_lines.extend(update_info['highlighted_text_list'])

        if received_update:
            self.log_view.display_log_update({
                # The loop may include one final batch after crossing the
                # refresh threshold. Render it whole instead of discarding its
                # remaining lines.
                'highlighted_text_list': highlighted_log_lines,
                'append': append,
            })

    def _update_acquisition_stats(self):
        now = time.time()
        elapsed = now - self._last_stats_refresh_time
        if elapsed < 0.5:
            return
        line_rate = (self._lines_received_count - self._last_stats_line_count) / elapsed
        self._last_stats_refresh_time = now
        self._last_stats_line_count = self._lines_received_count
        stats_text = (
            f'{line_rate:,.0f} lines/s | input backlog '
            f'{self.log_processing_input_queue.qsize()} batches'
        )
        if stats_text != self._last_acquisition_stats_text:
            self._window['-ACQUISITION_STATS-'].update(stats_text)
            self._last_acquisition_stats_text = stats_text

    def _filter_mcu_list(self, filter_string):
        selected_mcu = self._window['-MCU-'].get()
        if not filter_string:
            values = self._build_mcu_combo_values()
        else:
            input_text = filter_string.upper()
            values = [mcu for mcu in self.supported_mcu_list if input_text in mcu]
        self._window['-MCU-'].update(values=values, value=selected_mcu)

    def _load_config(self):
        try:
            return ConfigStore(self._config_file_path).load()
        except (OSError, ValueError) as error:
            print(f'Failed to load configuration: {error}')
            return ConfigStore.defaults()

    def _save_config(self):
        config = {
            'mcu_history': self.mcu_history,
            'last_interface': self.last_interface,
            'data_series': self.data_series
        }
        try:
            ConfigStore(self._config_file_path).save(config)
        except (OSError, TypeError, ValueError) as error:
            if hasattr(self, '_window'):
                sg.popup_error(f'Failed to save configuration: {error}')
            else:
                print(f'Failed to save configuration: {error}')

    def _build_mcu_combo_values(self):
        combo = []
        if self.mcu_history:
            combo.append('--- Last used ---')
            combo.extend(self.mcu_history)
        combo.append('--- All ---')
        combo.extend(self.supported_mcu_list)
        return combo

    def _update_mcu_combo(self):
        selected_mcu = self._window['-MCU-'].get()
        self._window['-MCU-'].update(values=self._build_mcu_combo_values())
        self._window['-MCU-'].update(value=selected_mcu)

    def _update_mcu_history(self, mcu):
        if mcu in self.supported_mcu_list:
            if mcu in self.mcu_history:
                self.mcu_history.remove(mcu)
            self.mcu_history.insert(0, mcu)
            self.mcu_history = self.mcu_history[:10]
            self._save_config()
            self._update_mcu_combo()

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
                for series_name, compiled_pattern in active_patterns:
                    values = extract_values(compiled_pattern, line)
                    if values:
                        samples = self.series_data.setdefault(
                            series_name, deque(maxlen=MAX_SERIES_SAMPLES)
                        )
                        for capture_index, value in enumerate(values, start=1):
                            samples.append((timestamp, value, capture_index))

    def _extract_plot_data(self, line):
        self._extract_plot_data_batch([line])

    # Grey + green + yellow dashboard color palette (matches UI theme)
    COLORS = ['#8BC34A', '#E6C229', '#4E9A5A', '#F2B441', '#B5D334', '#FFD24A', '#6FBF73']
    BG_COLOR = '#343434'
    SURFACE_COLOR = '#2E2E2E'
    TEXT_COLOR = '#A6A6A6'
    TEXT_BOLD = '#F0F0F0'
    GRID_COLOR = '#454545'
    SPINE_COLOR = '#5A5A5A'

    def _init_plot(self, canvas):
        import tkinter as tk

        for item in canvas.winfo_children():
            item.destroy()

        fig = plt.Figure(figsize=(6, 4), facecolor=self.BG_COLOR, dpi=100)
        ax = fig.add_subplot(111, facecolor=self.SURFACE_COLOR)

        ax.spines['top'].set_visible(False)
        ax.spines['right'].set_visible(False)
        for spine in ['bottom', 'left']:
            ax.spines[spine].set_color(self.SPINE_COLOR)
            ax.spines[spine].set_linewidth(0.8)

        ax.tick_params(axis='both', colors=self.TEXT_COLOR, labelsize=9, length=4, width=0.8)
        ax.grid(True, color=self.GRID_COLOR, linewidth=0.5, alpha=0.6, linestyle='-')
        ax.set_axisbelow(True)

        canvas_agg = FigureCanvasTkAgg(fig, master=canvas)
        canvas_agg.get_tk_widget().pack(fill='both', expand=True)

        self._connect_plot_view_callbacks(ax)

        toolbar = NavigationToolbar2Tk(canvas_agg, canvas)
        toolbar.pack_forget()

        btn_frame = tk.Frame(canvas, bg=self.BG_COLOR)
        btn_frame.pack(fill='x', side='bottom')

        btn_style = {
            'font': ('Segoe UI', 10),
            'bg': '#484848',
            'fg': '#F0F0F0',
            'activebackground': '#8BC34A',
            'activeforeground': '#1A1A1A',
            'relief': 'flat',
            'padx': 8,
            'pady': 2,
            'bd': 0,
        }

        def make_btn(parent, text, cmd):
            b = tk.Button(parent, text=text, command=cmd, **btn_style)
            b.pack(side='left', padx=1, pady=2)
            return b

        make_btn(btn_frame, 'Home', self._on_plot_home)
        make_btn(btn_frame, '\u25C0', toolbar.back)
        make_btn(btn_frame, '\u25B6', toolbar.forward)
        self._plot_pan_button = make_btn(btn_frame, 'Pan', self._toggle_plot_pan)
        self._plot_zoom_button = make_btn(btn_frame, 'Zoom', self._toggle_plot_zoom)
        make_btn(btn_frame, '\u2B07', toolbar.save_figure)

        canvas.bind('<Configure>', self._on_canvas_resize)

        return fig, ax, canvas_agg, toolbar

    def _connect_plot_view_callbacks(self, ax):
        ax.callbacks.connect('xlim_changed', self._on_plot_view_changed)
        ax.callbacks.connect('ylim_changed', self._on_plot_view_changed)

    def _on_plot_view_changed(self, _ax):
        if self._suppress_plot_view_callback or self._plot_global_start_time is None:
            return
        self._plot_view_active = True
        x_min, x_max = self.plot_ax.get_xlim()
        origin = self._plot_global_start_time
        self._plot_view_xlim_abs = (origin + x_min, origin + x_max)
        self._plot_view_y_limits = [
            axis.get_ylim() for axis in [self.plot_ax] + self.plot_axes
        ]

    def _on_plot_home(self):
        self.plot_toolbar.home()
        self._plot_view_active = False
        self._plot_view_xlim_abs = None
        self._plot_view_y_limits = []
        self._refresh_plot_mode_buttons()
        self._update_plot()

    def _toggle_plot_pan(self):
        self.plot_toolbar.pan()
        self._refresh_plot_mode_buttons()

    def _toggle_plot_zoom(self):
        self.plot_toolbar.zoom()
        self._refresh_plot_mode_buttons()

    def _refresh_plot_mode_buttons(self):
        mode = getattr(self.plot_toolbar, 'mode', None)
        mode_name = getattr(mode, 'name', str(mode)).lower()
        pan_active = 'pan' in mode_name
        zoom_active = 'zoom' in mode_name
        self._plot_pan_button.configure(
            background='#8BC34A' if pan_active else '#484848',
            foreground='#1A1A1A' if pan_active else '#F0F0F0',
        )
        self._plot_zoom_button.configure(
            background='#8BC34A' if zoom_active else '#484848',
            foreground='#1A1A1A' if zoom_active else '#F0F0F0',
        )

    def _smooth_data(self, times, values, n_points=2_000):
        x_min = x_max = None
        if self._current_plot_xlim is not None:
            x_min, x_max = self._current_plot_xlim
        return downsample_visible_samples(
            times, values, x_min=x_min, x_max=x_max, max_points=n_points,
        )

    def _generate_pattern(self, log_line, number_str):
        return generate_pattern(log_line, number_str)

    def _open_pattern_picker(self):
        import tkinter as tk

        FONT = ('Segoe UI', 10)
        FONT_MONO = ('Consolas', 10)

        dlg = sg.Window('Pattern Helper', [
            [sg.Text('Paste a sample log line:', font=FONT)],
            [sg.Multiline(key='-PICK_LOG-', size=(60, 3), font=FONT_MONO, no_scrollbar=True)],
            [sg.Text('Type the number to capture from that line:', font=FONT)],
            [sg.Input(key='-PICK_NUM-', size=(20, 1), font=FONT_MONO)],
            [sg.Text('Generated pattern:', font=FONT, text_color='#8BC34A')],
            [sg.Text('', key='-PICK_PREVIEW-', size=(55, 1), font=FONT_MONO, text_color='#F0F0F0')],
            [sg.Button('Apply', key='-PICK_APPLY-', font=FONT, button_color=('#1A1A1A', '#8BC34A')),
             sg.Button('Cancel', key='-PICK_CANCEL-', font=FONT, button_color=('#F0F0F0', '#484848'))]
        ], modal=True, font=FONT)

        while True:
            event, values = dlg.read()
            if event in (sg.WIN_CLOSED, '-PICK_CANCEL-'):
                dlg.close()
                return None
            if event == '-PICK_APPLY-':
                log_line = values['-PICK_LOG-'].strip()
                num_str = values['-PICK_NUM-'].strip()
                if log_line and num_str:
                    pattern = self._generate_pattern(log_line, num_str)
                    if pattern:
                        dlg.close()
                        return pattern
                    else:
                        sg.popup_error(f'Number "{num_str}" not found in the log line.', font=FONT)
            else:
                log_line = values['-PICK_LOG-'].strip()
                num_str = values['-PICK_NUM-'].strip()
                if log_line and num_str:
                    pattern = self._generate_pattern(log_line, num_str)
                    dlg['-PICK_PREVIEW-'].update(pattern if pattern else 'Number not found in line')

    def _series_snapshot(self, series_name):
        with self._series_lock:
            return list(self.series_data.get(series_name, ()))

    def _set_plot_window_seconds(self, value):
        try:
            window_seconds = float(value)
        except (TypeError, ValueError):
            return
        if window_seconds > 0:
            self.plot_window_seconds = window_seconds

    def _plot_samples(self, data, window_start_time):
        if self.rolling_plot_window and window_start_time is not None:
            return [entry for entry in data if entry[0] >= window_start_time]
        return data

    def _update_plot(self):
        canvas_elem = self._window['-CANVAS-']
        canvas = canvas_elem.TKCanvas

        if self.plot_fig is None:
            self.plot_fig, self.plot_ax, self.plot_canvas_agg, self.plot_toolbar = self._init_plot(canvas)

        self._suppress_plot_view_callback = True
        plot_series = [s for s in self.selected_plot_series if s]
        # Keep existing axes alive so Matplotlib's navigation history remains
        # valid across live redraws.
        target_extra_axes = max(len(plot_series) - 1, 0) if self.separate_y_axes else 0
        while len(self.plot_axes) > target_extra_axes:
            self.plot_axes.pop().remove()
        while len(self.plot_axes) < target_extra_axes:
            extra_ax = self.plot_ax.twinx()
            self._connect_plot_view_callbacks(extra_ax)
            self.plot_axes.append(extra_ax)

        self.plot_ax.clear()
        for extra_ax in self.plot_axes:
            extra_ax.clear()
        self.plot_lines = {}
        has_data = False

        self.plot_ax.spines['top'].set_visible(False)
        self.plot_ax.spines['right'].set_visible(False)
        for spine in ['bottom', 'left']:
            self.plot_ax.spines[spine].set_color(self.SPINE_COLOR)
            self.plot_ax.spines[spine].set_linewidth(0.8)
        self.plot_ax.tick_params(axis='both', colors=self.TEXT_COLOR, labelsize=9, length=4, width=0.8)
        self.plot_ax.grid(True, color=self.GRID_COLOR, linewidth=0.5, alpha=0.6, linestyle='-')
        self.plot_ax.set_axisbelow(True)

        global_start_time = None
        latest_time = None
        for series_name in plot_series:
            data = self._series_snapshot(series_name)
            if data:
                t0 = data[0][0]
                if global_start_time is None or t0 < global_start_time:
                    global_start_time = t0
                if latest_time is None or data[-1][0] > latest_time:
                    latest_time = data[-1][0]
        if self.rolling_plot_window and latest_time is not None:
            global_start_time = max(
                global_start_time,
                latest_time - self.plot_window_seconds,
            )

        self._plot_global_start_time = global_start_time
        self._current_plot_xlim = None
        if (self._plot_view_active and self._plot_view_xlim_abs is not None
                and global_start_time is not None):
            self._current_plot_xlim = (
                self._plot_view_xlim_abs[0] - global_start_time,
                self._plot_view_xlim_abs[1] - global_start_time,
            )

        series_payload = {
            series_name: self._plot_samples(
                self._series_snapshot(series_name), global_start_time,
            )
            for series_name in plot_series
        }

        if self.separate_y_axes and len(plot_series) > 1:
            has_data = self._plot_separate_axes(plot_series, global_start_time, series_payload)
        else:
            has_data = self._plot_shared_axes(plot_series, global_start_time, series_payload)

        if has_data:
            self.plot_ax.set_xlabel('Time  (s)', color=self.TEXT_COLOR, fontsize=10, labelpad=8)
            # Combine legends from all axes
            all_handles = []
            all_labels = []
            for ax in [self.plot_ax] + self.plot_axes:
                handles, labels = ax.get_legend_handles_labels()
                all_handles.extend(handles)
                all_labels.extend(labels)
            if all_handles:
                legend = self.plot_ax.legend(
                    all_handles, all_labels,
                    facecolor=self.SURFACE_COLOR, edgecolor=self.SPINE_COLOR,
                    labelcolor=self.TEXT_COLOR, fontsize=9, fancybox=True,
                    framealpha=0.85, borderpad=0.8, handlelength=1.5
                )
                legend.get_frame().set_linewidth(0.5)
        else:
            self.plot_ax.text(
                0.5, 0.5, 'No data yet', transform=self.plot_ax.transAxes,
                ha='center', va='center', color=self.TEXT_COLOR, fontsize=13,
                fontstyle='italic', alpha=0.6
            )

        if self._current_plot_xlim is not None:
            self.plot_ax.set_xlim(self._current_plot_xlim)
            axes = [self.plot_ax] + self.plot_axes
            for axis, y_limits in zip(axes, self._plot_view_y_limits):
                axis.set_ylim(y_limits)
        self._suppress_plot_view_callback = False

        self.plot_fig.tight_layout(pad=1.5)
        self.plot_canvas_agg.draw()

    def _plot_shared_axes(self, plot_series, global_start_time, series_payload):
        has_data = False
        all_values = []

        line_index = 0
        for series_name in plot_series:
            data = series_payload.get(series_name, [])
            if data:
                has_data = True
                values = [d[1] for d in data]
                times = [d[0] - global_start_time for d in data]
                all_values.extend(values)
                color = self.COLORS[line_index % len(self.COLORS)]
                line_index += 1

                t_smooth, v_smooth = self._smooth_data(times, values)

                self.plot_ax.plot(
                    t_smooth, v_smooth, color=color, linewidth=4,
                    alpha=0.25, solid_capstyle='round'
                )

                line, = self.plot_ax.plot(
                    t_smooth, v_smooth, label=series_name, color=color,
                    linewidth=2, solid_capstyle='round', antialiased=True
                )
                self.plot_lines[series_name] = line

        if has_data and all_values:
            y_min = min(all_values)
            y_max = max(all_values)
            y_range = y_max - y_min
            if y_range < 1e-10:
                y_range = max(abs(y_max) * 0.1, 1.0)
            y_margin = y_range * 0.05
            self.plot_ax.set_ylim(y_min - y_margin, y_max + y_margin)

            fill_index = 0
            for series_name in plot_series:
                data = series_payload.get(series_name, [])
                if data:
                    values = [d[1] for d in data]
                    times = [d[0] - global_start_time for d in data]
                    color = self.COLORS[fill_index % len(self.COLORS)]
                    fill_index += 1
                    t_smooth, v_smooth = self._smooth_data(times, values)
                    self.plot_ax.fill_between(
                        t_smooth, v_smooth, y_min - y_margin,
                        alpha=0.08, color=color, linewidth=0
                    )

        if has_data:
            self.plot_ax.set_ylabel('Value', color=self.TEXT_COLOR, fontsize=10, labelpad=8)

        return has_data

    def _plot_separate_axes(self, plot_series, global_start_time, series_payload):
        has_data = False
        axis_pool = [self.plot_ax] + self.plot_axes
        axis_index = 0

        for series_name in plot_series:
            data = series_payload.get(series_name, [])
            if not data:
                continue

            has_data = True
            values = [d[1] for d in data]
            times = [d[0] - global_start_time for d in data]
            color = self.COLORS[axis_index % len(self.COLORS)]
            ax = axis_pool[axis_index]
            axis_index += 1

            # Style the axis
            ax.spines['top'].set_visible(False)
            if axis_index == 1:
                ax.spines['right'].set_visible(False)
                ax.spines['left'].set_color(color)
                ax.spines['left'].set_linewidth(1.5)
                ax.tick_params(axis='y', colors=color, labelsize=9, length=4, width=0.8)
                ax.set_ylabel(series_name, color=color, fontsize=10, labelpad=8)
            else:
                ax.spines['left'].set_visible(False)
                ax.spines['right'].set_color(color)
                ax.spines['right'].set_linewidth(1.5)
                ax.tick_params(axis='y', colors=color, labelsize=9, length=4, width=0.8)
                ax.set_ylabel(series_name, color=color, fontsize=10, labelpad=8)
                # Offset the spine to avoid overlap
                ax.spines['right'].set_position(('outward', 60 * (axis_index - 2)))

            ax.tick_params(axis='x', colors=self.TEXT_COLOR, labelsize=9, length=4, width=0.8)

            t_smooth, v_smooth = self._smooth_data(times, values)

            ax.plot(
                t_smooth, v_smooth, color=color, linewidth=4,
                alpha=0.25, solid_capstyle='round'
            )

            line, = ax.plot(
                t_smooth, v_smooth, label=series_name, color=color,
                linewidth=2, solid_capstyle='round', antialiased=True
            )
            self.plot_lines[series_name] = line

            # Fill area
            y_min, y_max = min(values), max(values)
            y_range = y_max - y_min
            if y_range < 1e-10:
                y_range = max(abs(y_max) * 0.1, 1.0)
            y_margin = y_range * 0.05
            ax.fill_between(
                t_smooth, v_smooth, y_min - y_margin,
                alpha=0.08, color=color, linewidth=0
            )

        # Only first axis shows grid
        if has_data:
            self.plot_ax.grid(True, color=self.GRID_COLOR, linewidth=0.5, alpha=0.6, linestyle='-')
            self.plot_ax.set_axisbelow(True)

        return has_data

    def _on_canvas_resize(self, event):
        if self.plot_fig and event.width > 1 and event.height > 1:
            dpi = self.plot_fig.get_dpi()
            self.plot_fig.set_size_inches(event.width / dpi, event.height / dpi)
            self.plot_fig.tight_layout(pad=1.5)
            self.plot_canvas_agg.draw()

    def _export_series_csv(self):
        """Export retained series samples to an analysis-friendly CSV file."""
        with self._series_lock:
            series_snapshot = {
                name: list(samples)
                for name, samples in self.series_data.items()
                if samples
            }

        if not series_snapshot:
            sg.popup('No recorded series values to export.', title='Export CSV')
            return

        save_path = sg.popup_get_file(
            'Export data series', save_as=True, no_window=False,
            default_extension='csv', initial_folder=os.getcwd(),
            file_types=(('CSV files', '*.csv'),),
        )
        if not save_path:
            return

        try:
            with open(save_path, 'w', encoding='utf-8', newline='') as csv_file:
                writer = csv.writer(csv_file)
                writer.writerow(['series', 'capture_index', 'timestamp_s',
                                 'relative_time_s', 'value'])
                for series_name, samples in series_snapshot.items():
                    start_time = samples[0][0]
                    for timestamp, value, capture_index in samples:
                        writer.writerow([
                            series_name,
                            capture_index,
                            f'{timestamp:.6f}',
                            f'{timestamp - start_time:.6f}',
                            value,
                        ])
        except OSError as error:
            sg.popup_error(f'Failed to export CSV: {error}')

    def _clear_series_data(self):
        with self._series_lock:
            self.series_data = {}
            self._last_plot_data_lengths = {}
            self._last_series_values_content = ""
        self._window['-SERIES_VALUES-'].update('')
        self._update_plot()

    def handle_events(self, event, values):
        retVal = True
        if event == sg.WIN_CLOSED:
            retVal = False
        elif event == '-MCU-':
            selected = values['-MCU-']
            if selected in self.supported_mcu_list:
                self.current_mcu = selected
                self.mcu_filter_string = ""
            else:
                self._window['-MCU-'].update(value=self.current_mcu if hasattr(self, 'current_mcu') else '')
        elif event == '-MCU-KEYRELEASE-':
            self.mcu_filter_string = values['-MCU-']
            self.mcu_list_last_update_time = time.time()
        elif event == '-CONNECT-':
            try:
                selected_mcu = self._window['-MCU-'].get()
                selected_interface = self._window['-INTERFACE-'].get()
                self.last_interface = selected_interface
                self._save_config()
                self._set_connection_state('connecting')
                self._connect_thread = threading.Thread(
                    target=self._connect_in_background,
                    args=(selected_mcu, selected_interface),
                    name='jlink-connect',
                    daemon=True,
                )
                self._connect_thread.start()
            except Exception as e:
                sg.popup_error(str(e))
        elif event == '-DISCONNECT-':
            self._set_connection_state('disconnecting')
            threading.Thread(
                target=self._disconnect_in_background,
                name='jlink-disconnect',
                daemon=True,
            ).start()
        elif event == '-CLEAR-':
            self.log_processing_input_queue.put({'clear': True})
            self._clear_series_data()
        elif event == '-EXPORT_CSV-':
            self._export_series_csv()
        elif event == '-CLEAR_DATA-':
            self._clear_series_data()
        elif event == '-SAVE-':
            # Open a file save dialog
            save_path = sg.popup_get_file('Save log', save_as=True, no_window=False, default_extension='txt')
            if save_path:
                try:
                    raw_lines = self.log_handler['raw_lines']()
                    with open(save_path, 'w', encoding='utf-8') as log_file:
                        log_file.writelines(line + '\n' for line in raw_lines)
                except Exception as e:
                    sg.popup_error(f'Failed to save log: {e}')
        elif event == '-FILTER-':
            self.filter_input_string = values['-FILTER-']
        elif event == '-HIGHLIGHT-':
            # Update the log display when filter or highlight changes
            self.highlight_input_string = values['-HIGHLIGHT-']
        elif event == '-PAUSE-':
            # Toggle pause state
            current_text = self._window['-PAUSE-'].GetText()
            new_text = 'Unpause' if current_text == 'Pause' else 'Pause'
            self._window['-PAUSE-'].update(new_text)
            # Trigger update to show accumulated messages if unpaused
            self.log_processing_input_queue.put({"pause_string": new_text})
        elif event in ("-PLOT_SERIES_1-", "-PLOT_SERIES_2-", "-PLOT_SERIES_3-"):
            idx = int(event.split('_')[-1].rstrip('-')) - 1
            selected = values[event]
            self.selected_plot_series[idx] = '' if selected == '—' else selected
            self._last_plot_data_lengths = {}
            self._update_plot()
        elif event == '-ROLLING_WINDOW-':
            self.rolling_plot_window = values['-ROLLING_WINDOW-']
            self._window['-PLOT_WINDOW_SECONDS-'].update(disabled=not self.rolling_plot_window)
            self._set_plot_window_seconds(values['-PLOT_WINDOW_SECONDS-'])
            self._update_plot()
        elif event == '-PLOT_WINDOW_SECONDS-':
            self._set_plot_window_seconds(values['-PLOT_WINDOW_SECONDS-'])
            self._update_plot()
        elif event == '-SEPARATE_Y_AXES-':
            self.separate_y_axes = values['-SEPARATE_Y_AXES-']
            self._update_plot()
        elif event == '-ADD_SERIES-':
            name = values['-SERIES_NAME-'].strip()
            pattern = values['-SERIES_PATTERN-'].strip()
            if name and pattern:
                # Check if series name already exists
                if any(s['name'] == name for s in self.data_series):
                    sg.popup_error('A series with this name already exists!')
                else:
                    try:
                        compiled = compile_pattern(pattern)
                    except (ValueError, re.error) as error:
                        sg.popup_error(str(error))
                    else:
                        with self._series_lock:
                            self.data_series.append({'name': name, 'pattern': pattern})
                            self._series_patterns[name] = compiled
                            self.active_series_names.append(name)
                        self._update_series_ui()
                        self._window['-ACTIVE_SERIES-'].update(
                            set_to_index=[len(self.active_series_names) - 1]
                        )
                        self.selected_series_for_view = name
                        self._save_config()
                        self._window['-SERIES_NAME-'].update('')
                        self._window['-SERIES_PATTERN-'].update('')
            else:
                sg.popup_error('Please enter both a name and a pattern!')
        elif event == '-UPDATE_SERIES-':
            name = values['-SERIES_NAME-'].strip()
            pattern = values['-SERIES_PATTERN-'].strip()
            if name and pattern and self.selected_series_for_view:
                series = next((s for s in self.data_series if s['name'] == self.selected_series_for_view), None)
                duplicate = any(s['name'] == name for s in self.data_series if s is not series)
                if duplicate:
                    sg.popup_error('A series with this name already exists!')
                elif series:
                    try:
                        compiled = compile_pattern(pattern)
                    except (ValueError, re.error) as error:
                        sg.popup_error(str(error))
                    else:
                        with self._series_lock:
                            old_name = series['name']
                            series['name'] = name
                            series['pattern'] = pattern
                            del self._series_patterns[old_name]
                            self._series_patterns[name] = compiled
                            if old_name in self.active_series_names:
                                self.active_series_names[self.active_series_names.index(old_name)] = name
                            if old_name in self.series_data:
                                self.series_data[name] = self.series_data.pop(old_name)
                            self.selected_plot_series = [name if item == old_name else item
                                                        for item in self.selected_plot_series]
                            self.selected_series_for_view = name
                        self._update_series_ui()
                        for index, selected in enumerate(self.selected_plot_series, start=1):
                            self._window[f'-PLOT_SERIES_{index}-'].update(value=selected or '—')
                        self._save_config()
                        self._window['-SERIES_NAME-'].update('')
                        self._window['-SERIES_PATTERN-'].update('')
                        self._last_plot_data_lengths = {}
                        self._update_plot()
                else:
                    sg.popup_error('Series not found!')
            else:
                sg.popup_error('Select a series from the list first, then enter updated name and pattern!')
        elif event == '-REMOVE_SERIES-':
            selected_indices = self._window['-SERIES_LIST-'].get_indexes()
            if selected_indices:
                index = selected_indices[0]
                with self._series_lock:
                    removed_series = self.data_series.pop(index)
                    removed_name = removed_series['name']
                    if removed_name in self.active_series_names:
                        self.active_series_names.remove(removed_name)
                    self.series_data.pop(removed_name, None)
                    self._series_patterns.pop(removed_name, None)
                    self.selected_plot_series = ['' if item == removed_name else item
                                                 for item in self.selected_plot_series]
                    if self.selected_series_for_view == removed_name:
                        self.selected_series_for_view = ''
                for index, selected in enumerate(self.selected_plot_series, start=1):
                    self._window[f'-PLOT_SERIES_{index}-'].update(value=selected or '—')
                self._last_plot_data_lengths = {}
                self._update_series_values_view()
                self._update_plot()
                if self.active_series_names:
                    active_indices = [i for i, s in enumerate(self.data_series) if s['name'] in self.active_series_names]
                    self._update_series_ui()
                    self._window['-ACTIVE_SERIES-'].update(set_to_index=active_indices)
                else:
                    self._update_series_ui()
                self._save_config()
            else:
                sg.popup_error('Please select a series to remove!')
        elif event == '-PATTERN_HELP-':
            sg.popup(
                'Pattern Help\n'
                '\n'
                'Patterns define how to extract numeric values from log lines.\n'
                '\n'
                'Special tokens:\n'
                '  <N>  - Captures a number (integer or decimal)\n'
                '  *    - Matches any text (wildcard)\n'
                '\n'
                'Examples:\n'
                '  Log line:  "ADC value: 3.14 V"\n'
                '  Pattern:   "ADC value: <N> V"\n'
                '  Result:    captures 3.14\n'
                '\n'
                '  Log line:  "Sensor1=100 Sensor2=200"\n'
                '  Pattern:   "Sensor1=<N> *"\n'
                '  Result:    captures 100\n'
                '\n'
                '  Log line:  "Temperature: 25.6"\n'
                '  Pattern:   "*: <N>"\n'
                '  Result:    captures 25.6',
                title='Pattern Help',
                font=('Segoe UI', 10)
            )
        elif event == '-PICK_PATTERN-':
            pattern = self._open_pattern_picker()
            if pattern:
                self._window['-SERIES_PATTERN-'].update(pattern)
        elif event == '-ACTIVE_SERIES-':
            selected_indices = self._window['-ACTIVE_SERIES-'].get_indexes()
            if selected_indices:
                # Just update the values view, don't modify active_series_names
                self.selected_series_for_view = self.active_series_names[selected_indices[0]]
                self._last_series_values_content = ""
                self._update_series_values_view()
        elif event == '-ACTIVATE_SERIES-':
            selected_indices = self._window['-SERIES_LIST-'].get_indexes()
            if selected_indices:
                name = self.data_series[selected_indices[0]]['name']
                with self._series_lock:
                    if name not in self.active_series_names:
                        self.active_series_names.append(name)
                self._update_series_ui()
        elif event == '-DEACTIVATE_SERIES-':
            selected_indices = self._window['-ACTIVE_SERIES-'].get_indexes()
            if selected_indices:
                with self._series_lock:
                    for idx in sorted(selected_indices, reverse=True):
                        if idx < len(self.active_series_names):
                            self.active_series_names.pop(idx)
                self._update_series_ui()
        elif event == '-SERIES_LIST-':
            # When clicking on a series in the defined list, load its data for editing
            selected_indices = self._window['-SERIES_LIST-'].get_indexes()
            if selected_indices:
                series = self.data_series[selected_indices[0]]
                series_name = series['name']
                series_pattern = series['pattern']
                self.selected_series_for_view = series_name
                self._last_series_values_content = ""
                self._window['-SERIES_NAME-'].update(series_name)
                self._window['-SERIES_PATTERN-'].update(series_pattern)
                self._update_series_values_view()
        return retVal

    def _update_series_ui(self):
        """Update the series listbox and active series listbox"""
        series_names = [s['name'] for s in self.data_series]
        self._window['-SERIES_LIST-'].update(
            values=[f"{s['name']}: {s['pattern']}" for s in self.data_series]
        )
        self._window['-ACTIVE_SERIES-'].update(
            values=self.active_series_names
        )
        combo_values = ['—'] + series_names
        self._window["-PLOT_SERIES_1-"].update(values=combo_values)
        self._window['-PLOT_SERIES_2-'].update(values=combo_values)
        self._window['-PLOT_SERIES_3-'].update(values=combo_values)

    def _update_series_values_view(self):
        """Update the series values view with recorded data"""
        if not self.selected_series_for_view or self.selected_series_for_view not in self.series_data:
            self._window['-SERIES_VALUES-'].update('')
            self._last_series_values_content = ""
            return

        data = self._series_snapshot(self.selected_series_for_view)
        if not data:
            if self._last_series_values_content != 'No recorded values yet.':
                self._window['-SERIES_VALUES-'].update('No recorded values yet.')
                self._last_series_values_content = 'No recorded values yet.'
            return

        # Format the data for display
        lines = [f"Series: {self.selected_series_for_view}"]
        lines.append(f"Retained values: {len(data)} (maximum {MAX_SERIES_SAMPLES})")
        if len(data) > MAX_SERIES_VALUES_SHOWN:
            lines.append(f"Showing latest {MAX_SERIES_VALUES_SHOWN} values")
            data = data[-MAX_SERIES_VALUES_SHOWN:]
        lines.append("-" * 50)
        lines.append(f"{'Timestamp':<20} {'Value':<15}")
        lines.append("-" * 50)

        start_time = data[0][0] if data else 0
        for entry in data:
            timestamp = entry[0]
            value = entry[1]
            relative_time = timestamp - start_time
            lines.append(f"{relative_time:>8.3f}s        {value:>10.3f}")

        content = '\n'.join(lines)
        if content != self._last_series_values_content:
            self._window['-SERIES_VALUES-'].update(content)
            self._window['-SERIES_VALUES-'].Widget.see('end')
            self._last_series_values_content = content

    def run(self):
        self._processing_thread = threading.Thread(
            target=self._log_processing_thread,
            name='log-processing',
            daemon=True,
        )
        self._processing_thread.start()

        try:
            # GUI event loop
            while True:
                #time.sleep(0.1)

                # Check events
                event, values = self._window.read(timeout=100)
                if self.handle_events(event, values) == False:
                    break
                self._poll_connection_control_queue()

                # Handle widget highlighting
                input_update = self.log_view.handle_widget_highlighting(
                    self.filter_input_string,
                    self.highlight_input_string,
                    self.mcu_filter_string
                )
                if "mcu_string" in input_update:
                    self._filter_mcu_list(input_update["mcu_string"])

                # Handle log processing on input changes
                if input_update != {}:
                    self.log_processing_input_queue.put(input_update)

                # Update log
                current_time = time.time()
                if current_time - self.last_processed_time >= self.log_update_time_interval_s:
                    self._process_display_output_queue()
                    self._update_acquisition_stats()
                    self.last_processed_time = current_time

                    # Update series values view if a series is selected
                    if self.selected_series_for_view:
                        self._update_series_values_view()

                       # Update plot if a series is selected and data changed
                    plot_series = [s for s in self.selected_plot_series if s]
                    plot_interval = PLOT_UPDATE_TIME_INTERVAL_ms / 1000.0
                    if plot_series and current_time - self._last_plot_refresh_time >= plot_interval:
                        data_changed = False
                        with self._series_lock:
                            for series_name in plot_series:
                                samples = self.series_data.get(series_name)
                                marker = samples[-1][0] if samples else 0
                                if marker != self._last_plot_data_lengths.get(series_name, 0):
                                    self._last_plot_data_lengths[series_name] = marker
                                    data_changed = True
                        if data_changed:
                            self._last_plot_refresh_time = current_time
                            self._update_plot()

                if self._gui_connected and not self._rtt_handler.is_connected:
                    # Reader failures must not leave a stale green status dot.
                    self._update_gui_status(False)

        finally:
            # Keep consuming input while the RTT reader stops; a bounded queue
            # could otherwise leave that reader blocked in put() during join.
            self._rtt_handler.disconnect()
            self._stop_processing.set()
            if self._processing_thread and self._processing_thread.is_alive():
                self._processing_thread.join(timeout=2)
            self._save_config()
            if self.plot_fig:
                plt.close(self.plot_fig)
            self._window.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='RTT GUI')
    parser.add_argument('--demo-messages', action='store_true', help='Enable demo mode with sample log messages')
    args = parser.parse_args()

    viewer = RTTViewer(demo=args.demo_messages)
    viewer.run()                # Update history on successful connection
