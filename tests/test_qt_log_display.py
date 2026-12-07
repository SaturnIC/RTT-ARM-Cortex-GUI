import os
import queue
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qt_rtt_gui import MAX_LOG_LINES_PER_REFRESH, QtRTTViewer


def test_display_coalescing_does_not_truncate_final_batch():
    display_queue = queue.Queue()
    first_lines = [(f"line {index}", False)
                   for index in range(MAX_LOG_LINES_PER_REFRESH - 1)]
    final_lines = [("penultimate", False), ("last", False)]
    display_queue.put({"highlighted_text_list": first_lines, "append": True})
    display_queue.put({"highlighted_text_list": final_lines, "append": True})
    log_display = Mock()
    viewer = SimpleNamespace(
        display_output_queue=display_queue,
        log_display=log_display,
    )

    QtRTTViewer._process_display_output_queue(viewer)

    update = log_display.display_log_update.call_args.args[0]
    assert update["highlighted_text_list"] == first_lines + final_lines
    assert display_queue.empty()
