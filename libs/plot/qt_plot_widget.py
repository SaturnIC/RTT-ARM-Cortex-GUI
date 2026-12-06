"""Interactive PySide6 + pyqtgraph chart with viewport-aware rendering."""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout

from libs.plot.series_plot_data import downsample_visible_samples


class QtPlotWidget(QWidget):
    """Live plotting widget using pyqtgraph's interactive ViewBox controls."""

    COLORS = ["#8BC34A", "#E6C229", "#4E9A5A", "#F2B441", "#B5D334", "#FFD24A", "#6FBF73"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.graph = pg.PlotWidget(self)
        self.plot_item = self.graph.getPlotItem()
        self.plot_item.showGrid(x=True, y=True, alpha=0.25)
        self.plot_item.setLabel("bottom", "Time", units="s")
        self.plot_item.setMouseEnabled(x=True, y=True)
        self.plot_item.addLegend(offset=(10, 10))
        self.graph.setBackground("#2E2E2E")
        axis_pen = pg.mkPen("#6E6E6E", width=1)
        self.plot_item.getAxis("bottom").setPen(axis_pen)
        self.plot_item.getAxis("left").setPen(axis_pen)
        if hasattr(self.plot_item, "grid"):
            self.plot_item.grid.setPen(pg.mkPen("#454545", width=1))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.graph)

        self._secondary_views = []
        self._secondary_axes = []
        self._rendered_data = {}
        self._payload = {}
        self._selected_series = []
        self._separate_y_axes = False
        self._rolling_window_seconds = None
        self._follow_live = True
        self._updating_view = False
        self._saved_y_ranges = []
        self._saved_x_range = None
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(50)
        self._render_timer.timeout.connect(self._render)

        self.plot_item.getViewBox().sigRangeChanged.connect(self._on_range_changed)
        self.plot_item.getViewBox().sigResized.connect(self._sync_secondary_views)
        self.graph.sceneObj.sigMouseClicked.connect(self._on_mouse_clicked)

    @property
    def follow_live(self):
        return self._follow_live

    @property
    def rendered_data(self):
        """Mapping of rendered line labels to relative (x, y) arrays."""
        return self._rendered_data

    def home_view(self):
        self._follow_live = True
        self._saved_y_ranges = []
        self._saved_x_range = None
        self._render_now()

    def set_follow_live(self, enabled):
        self._follow_live = bool(enabled)
        if enabled:
            self._saved_y_ranges = []
            self._saved_x_range = None
        self._render_now()

    def update_series(self, series_payload, selected_series, separate_y_axes=False,
                      rolling_window_seconds=None):
        self._payload = {
            name: list(values)
            for name, values in series_payload.items()
        }
        self._selected_series = [
            name for name in selected_series
            if name and name in self._payload and self._payload[name]
        ]
        self._separate_y_axes = bool(separate_y_axes)
        self._rolling_window_seconds = (
            float(rolling_window_seconds)
            if rolling_window_seconds and rolling_window_seconds > 0
            else None
        )
        self._render_now()

    def _on_mouse_clicked(self, _event):
        self._follow_live = False
        self._save_current_ranges()
        self._render_timer.start()

    def _on_range_changed(self, *_args):
        if not self._updating_view:
            self._follow_live = False
            self._save_current_ranges()
            self._render_timer.start()

    def _render_now(self):
        self._render_timer.stop()
        self._render()

    def _sync_secondary_views(self):
        primary_rect = self.plot_item.getViewBox().sceneBoundingRect()
        for view in self._secondary_views:
            view.setGeometry(primary_rect)
            view.linkedViewChanged(self.plot_item.getViewBox(), view.XAxis)

    def _relative_series(self):
        selected = []
        all_entries = []
        for name in self._selected_series:
            entries = self._payload.get(name, [])
            if not entries:
                continue
            selected.append((name, entries))
            all_entries.extend(entries)
        if not all_entries:
            return []
        origin = min(entry[0] for entry in all_entries)
        latest = max(entry[0] for entry in all_entries)
        x_min_abs = origin
        x_max_abs = latest
        if self._rolling_window_seconds is not None:
            x_min_abs = max(origin, latest - self._rolling_window_seconds)
        x_min = x_min_abs - origin
        x_max = x_max_abs - origin

        if not self._follow_live:
            try:
                rect = self.plot_item.getViewBox().viewRect()
                if rect.width() > 0:
                    x_min, x_max = rect.left(), rect.right()
            except Exception:
                pass

        lines = []
        for name, entries in selected:
            by_capture = {}
            for timestamp, value, capture_index in entries:
                by_capture.setdefault(capture_index, []).append((timestamp, value))
            for capture_index in sorted(by_capture):
                samples = by_capture[capture_index]
                times = np.asarray([sample[0] - origin for sample in samples])
                values = np.asarray([sample[1] for sample in samples])
                visible = (times >= x_min) & (times <= x_max)
                times = times[visible]
                values = values[visible]
                if len(times) == 0:
                    continue
                times, values = downsample_visible_samples(
                    times, values,
                    x_min=x_min,
                    x_max=x_max,
                    max_points=max(200, min(4_000, self.width() * 2)),
                )
                label = name if max(by_capture) == 1 else f"{name} #{capture_index}"
                lines.append((label, capture_index, times, values))
        return lines

    def _render(self):
        lines = self._relative_series()
        self._updating_view = True
        try:
            self.plot_item.clear()
            for view in self._secondary_views:
                view.clear()

            self._rendered_data = {}
            self._setup_secondary_views(len(lines) if self._separate_y_axes else 1)
            if not lines:
                self.plot_item.setTitle("No data yet", color="#A6A6A6")
                return

            primary_view = self.plot_item.getViewBox()
            for index, (label, _capture_index, times, values) in enumerate(lines):
                color = self.COLORS[index % len(self.COLORS)]
                secondary_index = index - 1
                if self._separate_y_axes and index > 0 and secondary_index < len(self._secondary_views):
                    target_view = self._secondary_views[secondary_index]
                else:
                    target_view = primary_view
                curve = pg.PlotDataItem(
                    times,
                    values,
                    pen=pg.mkPen(color, width=2),
                    fillLevel=float(np.min(values)),
                    fillBrush=pg.mkBrush(QColor(color).lighter(150)),
                    name=label,
                )
                # Viewport filtering is already done above; avoid
                # PlotDataItem.setClipToView(), which has a pyqtgraph 0.14
                # ViewBox-parent bug when curves are dynamically re-added.
                curve.setDownsampling(auto=True, method="peak")
                target_view.addItem(curve)
                self._rendered_data[label] = (times, values)

            self.plot_item.setTitle("", color="#A6A6A6")
            self._apply_view_ranges(lines)
            self._sync_secondary_views()
        finally:
            self._updating_view = False

    def _setup_secondary_views(self, line_count):
        target_secondary_count = max(0, min(2, line_count - 1)) if self._separate_y_axes else 0
        while len(self._secondary_views) < target_secondary_count:
            view = pg.ViewBox()
            self.plot_item.scene().addItem(view)
            axis = pg.AxisItem("right") if not self._secondary_axes else pg.AxisItem("right")
            self.plot_item.layout.addItem(axis, 2, 3 + len(self._secondary_axes))
            axis.linkToView(view)
            view.setXLink(self.plot_item.getViewBox())
            view.sigRangeChanged.connect(self._on_range_changed)
            self._secondary_views.append(view)
            self._secondary_axes.append(axis)

        for index, (view, axis) in enumerate(zip(self._secondary_views, self._secondary_axes)):
            visible = index < target_secondary_count
            view.setVisible(visible)
            axis.setVisible(visible)
            if visible:
                color = self.COLORS[(index + 1) % len(self.COLORS)]
                axis.setPen(pg.mkPen(color))

    def _apply_view_ranges(self, lines):
        primary = self.plot_item.getViewBox()
        if self._follow_live:
            primary.enableAutoRange(axis="y")
            for view in self._secondary_views:
                view.enableAutoRange(axis="y")
            if lines:
                all_x = np.concatenate([line[2] for line in lines])
                self._updating_view = True
                primary.setXRange(float(np.min(all_x)), float(np.max(all_x)), padding=0.02)
            return

        if self._saved_x_range is not None:
            primary.setXRange(*self._saved_x_range, padding=0)
        else:
            x_values = [line[2] for line in lines if len(line[2])]
            if x_values:
                all_x = np.concatenate(x_values)
                primary.setXRange(float(np.min(all_x)), float(np.max(all_x)), padding=0.02)
        for index, view in enumerate([primary] + self._secondary_views):
            if index < len(self._saved_y_ranges):
                y_min, y_max = self._saved_y_ranges[index]
                if y_max > y_min:
                    view.setYRange(y_min, y_max, padding=0)

    def _save_current_ranges(self):
        rect = self.plot_item.getViewBox().viewRect()
        self._saved_x_range = (rect.left(), rect.right())
        self._saved_y_ranges = []
        for view in [self.plot_item.getViewBox()] + self._secondary_views:
            y_min, y_max = view.viewRect().bottom(), view.viewRect().top()
            self._saved_y_ranges.append((y_min, y_max))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_secondary_views()
        self._render_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_secondary_views()
