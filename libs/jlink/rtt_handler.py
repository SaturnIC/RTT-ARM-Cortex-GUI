import codecs
import pylink
import queue
import re
import threading
from libs.jlink.rtt_handler_interface import RTTHandlerInterface


class RTTHandler(RTTHandlerInterface):
    _MAX_READS_PER_LOOP = 8
    _MAX_LINES_PER_BATCH = 256
    _DISCONNECT_JOIN_TIMEOUT_s = 2.0

    def __init__(self, log_processing_input_queue):
        self._jlink = pylink.JLink()
        self._supported_mcu_list = [self._jlink.supported_device(i).name.upper() for i in range(self._jlink.num_supported_devices())]
        self._log_queue = log_processing_input_queue
        self._connected = False
        self._connected_mcu = None
        self._rtt_thread = None
        self._buffer = ""
        self._byte_buffer = b""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="ignore")
        self._stop_event = threading.Event()
        self._connection_lock = threading.Lock()
        self._ansi_pattern = re.compile(rb'\x1b\[[0-9;]*[a-zA-Z]')
        self._partial_ansi_pattern = re.compile(rb'\x1b(?:\[[0-9;]*)?$')

    def connect(self, mcu_name, interface='SWD', block_address=None):
        """
        Connect to the specified MCU and start RTT.

        Args:
            mcu_name (str): Name of the MCU to connect to.
            interface (str): Interface to use ('SWD' or 'JTAG').
            block_address (int, optional): Address of the RTT control block.

        Returns:
            bool: True if connection was successful, False otherwise.
        """
        with self._connection_lock:
            if self._connected or (self._rtt_thread is not None and self._rtt_thread.is_alive()):
                raise Exception("Connection failed: an RTT reader is already active")

            self._stop_event.clear()
            self._buffer = ""
            self._byte_buffer = b""
            self._decoder.reset()
            try:
                self._jlink.open()
                self._log_queue.put({"line": "connecting to %s via %s...\n" % (mcu_name, interface)})
                if interface == 'SWD':
                    self._jlink.set_tif(pylink.enums.JLinkInterfaces.SWD)
                elif interface == 'JTAG':
                    self._jlink.set_tif(pylink.enums.JLinkInterfaces.JTAG)
                else:
                    raise ValueError(f"Unsupported interface: {interface}")
                self._jlink.connect(mcu_name)
                self._log_queue.put({"line": "connected, starting RTT...\n"})
                self._jlink.rtt_start(block_address)
                self._connected = True
                self._connected_mcu = mcu_name

                self._rtt_thread = threading.Thread(
                    target=self._read_rtt,
                    daemon=True
                )
                self._rtt_thread.start()
                return True
            except Exception as e:
                self._connected = False
                self._connected_mcu = None
                self._stop_event.set()
                self._rtt_thread = None
                self._close_jlink()
                raise Exception(f'Connection failed: {str(e)}') from e

    def get_connection_info(self):
        """Return probe and target details when available from J-Link."""
        info = {'target': self._connected_mcu}
        probe_attributes = {
            'probe': 'product_name',
            'serial_number': 'serial_number',
            'firmware': 'firmware',
        }
        for label, attribute in probe_attributes.items():
            try:
                value = getattr(self._jlink, attribute)
            except Exception:
                value = None
            if value not in (None, ''):
                info[label] = str(value)
        return info

    def disconnect(self):
        with self._connection_lock:
            self._connected = False
            self._connected_mcu = None
            self._stop_event.set()
            thread = self._rtt_thread

        if thread is not None and thread is not threading.current_thread():
            # Bound the wait so a reader stuck in a blocking J-Link call cannot
            # hang disconnect() forever.
            thread.join(timeout=self._DISCONNECT_JOIN_TIMEOUT_s)

        with self._connection_lock:
            self._connected = False
            self._stop_event.set()
            self._rtt_thread = None

        # Close outside the lock so a slow/hung native close cannot hold
        # _connection_lock and deadlock a later connect()/disconnect().
        self._close_jlink()

    def _close_jlink(self):
        try:
            self._jlink.rtt_stop()
        except Exception:
            pass
        try:
            self._jlink.close()
        except Exception:
            pass

    def remove_ansi_bytes(self, byte_str: bytes) -> bytes:
        """Remove complete ANSI escape sequences from a byte string."""
        return self._ansi_pattern.sub(b'', byte_str)

    def _clean_bytes(self, data, final=False):
        """Clean terminal sequences while retaining incomplete sequences."""
        data = self._byte_buffer + bytes(data)
        self._byte_buffer = b""

        if not final:
            partial_ansi = self._partial_ansi_pattern.search(data)
            if partial_ansi:
                self._byte_buffer = data[partial_ansi.start():]
                data = data[:partial_ansi.start()]
            elif data.endswith(b'\n\xff'):
                # Wait for the optional terminal zero after FF.
                self._byte_buffer = data[-2:]
                data = data[:-2]
            elif data.endswith(b'\n'):
                # A following FF may modify this newline.
                self._byte_buffer = data[-1:]
                data = data[:-1]

        data = self.remove_ansi_bytes(data)
        data = data.replace(b'\n\xff0', b'\n').replace(b'\n\xff', b'\n')
        if final:
            data += self._byte_buffer
            data = self.remove_ansi_bytes(data)
            data = data.replace(b'\n\xff0', b'\n').replace(b'\n\xff', b'\n')
            self._byte_buffer = b""
        return data

    def _insert_lines_in_log_processing_queue(self, lines):
        lines = [line for line in lines if line]
        if lines:
            self._log_queue.put({"lines": lines})

    def _process_data(self, data):
        text = self._decoder.decode(self._clean_bytes(data))
        self._buffer += text.replace('\r', '')
        *complete, self._buffer = self._buffer.split('\n')
        return [line + '\n' for line in complete]

    def _flush_buffer(self):
        text = self._decoder.decode(self._clean_bytes(b"", final=True), final=True)
        self._buffer += text.replace('\r', '')
        if self._buffer:
            line, self._buffer = self._buffer, ""
            self._insert_lines_in_log_processing_queue([line])

    def _read_rtt(self):
        """Continuously read RTT data and put bounded line batches on the queue."""
        read_error = None
        try:
            while not self._stop_event.is_set():
                received_data = False
                lines = []
                for _ in range(self._MAX_READS_PER_LOOP):
                    data = self._jlink.rtt_read(0, 4096)
                    if not data:
                        break
                    received_data = True
                    lines.extend(self._process_data(data))
                    while len(lines) >= self._MAX_LINES_PER_BATCH:
                        self._insert_lines_in_log_processing_queue(lines[:self._MAX_LINES_PER_BATCH])
                        lines = lines[self._MAX_LINES_PER_BATCH:]

                self._insert_lines_in_log_processing_queue(lines)
                if not received_data:
                    self._stop_event.wait(0.001)
        except Exception as e:
            read_error = e
        finally:
            self._connected = False
            self._connected_mcu = None
            self._stop_event.set()
            self._flush_buffer()
            if read_error is not None:
                self._insert_lines_in_log_processing_queue([f"RTT read error: {read_error}\n"])

    def get_supported_mcus(self):
        """Get the list of supported MCUs."""
        return self._supported_mcu_list

    @property
    def is_connected(self):
        """Check if currently connected to an MCU."""
        return self._connected

    @property
    def log_queue(self):
        """Get the queue containing RTT log data."""
        return self._log_queue
