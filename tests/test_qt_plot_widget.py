import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import numpy as np

from libs.plot.qt_plot_widget import QtPlotWidget


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def make_widget(qapp):
    widget = QtPlotWidget()
    widget.resize(800, 600)
    widget.show()
    return widget


def test_payload_maps_to_one_line_per_capture(qapp):
    widget = make_widget(qapp)
    payload = {
        "temperature": [
            (0.0, 10.0, 1),
            (1.0, 11.0, 1),
            (0.0, 20.0, 2),
            (1.0, 21.0, 2),
        ],
    }
    widget.update_series(payload, ["temperature"], separate_y_axes=True)

    assert set(widget.rendered_data) == {"temperature #1", "temperature #2"}
    np.testing.assert_allclose(widget.rendered_data["temperature #1"][0], [0.0, 1.0])
    np.testing.assert_allclose(widget.rendered_data["temperature #1"][1], [10.0, 11.0])


def test_rolling_window_filters_to_latest_samples(qapp):
    widget = make_widget(qapp)
    payload = {"signal": [(float(index), float(index), 1) for index in range(11)]}
    widget.update_series(payload, ["signal"], rolling_window_seconds=2.0)

    times, _values = widget.rendered_data["signal"]
    assert float(times[0]) == pytest.approx(8.0)
    assert float(times[-1]) == pytest.approx(10.0)


def test_home_view_restores_follow_mode(qapp):
    widget = make_widget(qapp)
    widget.update_series({"signal": [(0.0, 1.0, 1), (1.0, 2.0, 1)]}, ["signal"])
    widget.set_follow_live(False)
    assert widget.follow_live is False

    widget.home_view()
    assert widget.follow_live is True
    assert "signal" in widget.rendered_data
