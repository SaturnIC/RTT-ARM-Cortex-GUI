"""Per-session log filtering, highlighting, pausing, and retention."""

from collections import deque
import threading

GUI_MINIMUM_REFRESH_INTERVAL_s = 0.5
DEFAULT_MAX_LOG_LINES = 100_000


class LogProcessor:
    """Thread-safe log state with O(1) appends and batch processing."""

    def __init__(self, max_lines=DEFAULT_MAX_LOG_LINES):
        self.max_lines = max_lines
        self._raw_lines = deque(maxlen=max_lines)
        self._filtered_lines = deque(maxlen=max_lines)
        self._paused_lines = None
        self._paused = False
        self._filter = ""
        self._highlight = ""
        self._lock = threading.Lock()

    @staticmethod
    def _matches_filter(line, filter_string):
        return not filter_string or filter_string in line.lower()

    @staticmethod
    def _highlight_lines(lines, highlight_string):
        highlight_string = highlight_string.lower()
        return [
            (line, bool(highlight_string and highlight_string in line.lower()))
            for line, _ in lines
        ]

    def _visible_source(self):
        return self._paused_lines if self._paused else self._raw_lines

    def process_batch(self, lines=(), filter_string=None, highlight_string=None,
                      pause_string=None, clear=False):
        """Process a batch and return one display update.

        Filter/highlight/pause commands apply to the complete batch. This is
        intentional: GUI commands are queued in order, and batching avoids the
        former O(n^2) behavior of re-copying the log for every incoming line.
        """
        with self._lock:
            if clear:
                self._raw_lines.clear()
                self._filtered_lines.clear()
                self._paused_lines = [] if self._paused else None
                return {"highlighted_text_list": [], "append": False}

            previous_paused = self._paused
            filter_changed = filter_string is not None and filter_string != self._filter
            highlight_changed = highlight_string is not None and highlight_string != self._highlight

            if filter_string is not None:
                self._filter = filter_string
            if highlight_string is not None:
                self._highlight = highlight_string
            if pause_string is not None:
                self._paused = pause_string == "Unpause"

            pause_changed = previous_paused != self._paused
            if pause_changed and self._paused:
                # Freeze exactly what was visible before this batch arrived.
                self._paused_lines = list(self._raw_lines)
            elif pause_changed:
                self._paused_lines = None

            new_lines = []
            for text in lines:
                # Batches normally contain complete lines, but split() also
                # supports controllers and demos supplying multi-line strings.
                new_lines.extend((line, False) for line in text.splitlines() if line)

            if new_lines:
                self._raw_lines.extend(new_lines)

            reprint = clear or pause_changed or filter_changed or highlight_changed
            if reprint:
                source = self._visible_source()
                filter_lower = self._filter.lower()
                filtered = deque(
                    (item for item in source
                     if self._matches_filter(item[0], filter_lower)),
                    maxlen=self.max_lines,
                )
                self._filtered_lines = filtered
                return {
                    "highlighted_text_list": self._highlight_lines(filtered, self._highlight),
                    "append": False,
                }

            if self._paused or not new_lines:
                return {"highlighted_text_list": [], "append": True}

            filter_lower = self._filter.lower()
            new_filtered = [
                item for item in new_lines
                if self._matches_filter(item[0], filter_lower)
            ]
            self._filtered_lines.extend(new_filtered)
            return {
                "highlighted_text_list": self._highlight_lines(new_filtered, self._highlight),
                "append": True,
            }

    def process(self, new_text="", filter_string=None, highlight_string=None,
                pause_string=None):
        return self.process_batch(
            [new_text] if new_text else [],
            filter_string=filter_string,
            highlight_string=highlight_string,
            pause_string=pause_string,
        )

    def clear(self):
        return self.process_batch(clear=True)

    def raw_lines(self):
        with self._lock:
            return [line for line, _ in self._raw_lines]


def create_log_processor_and_displayer(log_view):
    """Create an isolated processor for one viewer session."""
    processor = LogProcessor()
    return {
        "process": processor.process,
        "process_batch": processor.process_batch,
        "clear": processor.clear,
        "raw_lines": processor.raw_lines,
    }
