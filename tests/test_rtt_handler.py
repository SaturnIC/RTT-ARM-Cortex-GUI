"""Focused tests for incremental RTT acquisition and connection lifecycle."""

import os
import queue
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from libs.jlink.rtt_handler import RTTHandler
import libs.jlink.rtt_handler as rtt_handler_module


class FakeJLink:
    def __init__(self, reads=()):
        self.reads = list(reads)
        self.handler = None
        self.reader_alive_at_stop = None
        self.closed = False

    def supported_device(self, index):
        return SimpleNamespace(name="test_mcu")

    def num_supported_devices(self):
        return 1

    def open(self):
        pass

    def set_tif(self, interface):
        pass

    def connect(self, mcu_name):
        pass

    def rtt_start(self, block_address):
        pass

    def rtt_read(self, channel, size):
        if self.reads:
            value = self.reads.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        self.handler._stop_event.wait(0.01)
        return []

    def rtt_stop(self):
        thread = self.handler._rtt_thread
        self.reader_alive_at_stop = thread is not None and thread.is_alive()

    def close(self):
        self.closed = True


def make_handler(monkeypatch, reads=()):
    fake = FakeJLink(reads)
    monkeypatch.setattr(rtt_handler_module.pylink, "JLink", lambda: fake)
    log_queue = queue.Queue()
    handler = RTTHandler(log_queue)
    fake.handler = handler
    return handler, fake, log_queue


def get_data_items(log_queue):
    items = [log_queue.get(timeout=1), log_queue.get(timeout=1)]
    while True:
        try:
            items.append(log_queue.get_nowait())
        except queue.Empty:
            return items


def wait_for_lines(log_queue, count):
    deadline = time.monotonic() + 1
    items = []
    lines = []
    while len(lines) < count and time.monotonic() < deadline:
        try:
            item = log_queue.get(timeout=0.05)
        except queue.Empty:
            continue
        items.append(item)
        if "lines" in item:
            lines.extend(item["lines"])
        elif not item["line"].startswith(("connecting", "connected")):
            lines.append(item["line"])
    return items, lines


def test_incremental_utf8_lines_and_leading_digits(monkeypatch):
    encoded = "温度01\n".encode("utf-8")
    reads = [b"001 first\n", encoded[:1], encoded[1:4], encoded[4:], b"last011"]
    handler, fake, log_queue = make_handler(monkeypatch, reads)
    handler.connect("test_mcu")
    assert handler.get_connection_info() == {"target": "test_mcu"}
    items, lines = wait_for_lines(log_queue, 2)
    handler.disconnect()
    items.append(log_queue.get(timeout=1))
    lines.extend(items[-1]["lines"])

    assert lines == ["001 first\n", "温度01\n", "last011"]
    assert any("001 first\n" in item.get("lines", []) for item in items)
    assert all("line" not in item or "lines" not in item for item in items)
    assert fake.reader_alive_at_stop is False
    assert fake.closed


def test_complete_line_does_not_wait_for_more_data(monkeypatch):
    handler, _, log_queue = make_handler(monkeypatch, [b"boot message\n"])
    handler.connect("test_mcu")
    _, lines = wait_for_lines(log_queue, 1)

    assert lines == ["boot message\n"]
    handler.disconnect()


def test_ansi_and_ff_sequences_across_reads(monkeypatch):
    handler, _, log_queue = make_handler(monkeypatch, [
        b"\x1b[3", b"1mred\x1b[0", b"m\nvalue\n\xff", b"0next\n"
    ])
    handler.connect("test_mcu")
    _, lines = wait_for_lines(log_queue, 3)
    handler.disconnect()

    assert lines == ["red\n", "value\n", "next\n"]


def test_read_error_is_reported_and_clears_connected(monkeypatch):
    handler, _, log_queue = make_handler(monkeypatch, [RuntimeError("read failed")])
    handler.connect("test_mcu")
    _, lines = wait_for_lines(log_queue, 1)

    assert lines == ["RTT read error: read failed\n"]
    assert handler.is_connected is False
    handler.disconnect()


def test_connection_setup_error_cleans_up(monkeypatch):
    handler, fake, _ = make_handler(monkeypatch)
    fake.rtt_start = Mock(side_effect=ValueError("setup failed"))

    with pytest.raises(Exception, match="Connection failed: setup failed"):
        handler.connect("test_mcu")

    assert handler.is_connected is False
    assert handler._rtt_thread is None
    assert fake.closed
