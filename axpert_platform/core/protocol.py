from __future__ import annotations

import logging
import threading
import time
from typing import Protocol

try:
    import serial
except Exception:  # pragma: no cover
    serial = None

try:
    import usb.core
    import usb.util
except Exception:  # pragma: no cover
    usb = None
else:  # pragma: no cover
    usb = type("usbmodule", (), {"core": usb.core, "util": usb.util})

_LOGGER = logging.getLogger(__name__)


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...
    def read_until(self, terminator: bytes = b"\r") -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def reset_output_buffer(self) -> None: ...


class USBConnection:
    """USB HID connection to Voltronic-compatible inverter."""

    def __init__(self, vid: int = 0x0665, pid: int = 0x5161, timeout: int = 5000):
        self.vid = vid
        self.pid = pid
        self.timeout = timeout
        self.dev = None
        self.ep_in = None
        self.ep_out = None

    def __enter__(self) -> "USBConnection":
        if usb is None:  # pragma: no cover
            raise RuntimeError("pyusb is not installed")
        self.dev = usb.core.find(idVendor=self.vid, idProduct=self.pid)
        if self.dev is None:
            raise ValueError(f"Device {hex(self.vid)}:{hex(self.pid)} not found")

        if self.dev.is_kernel_driver_active(0):
            try:
                self.dev.detach_kernel_driver(0)
            except usb.core.USBError as exc:
                _LOGGER.warning("Could not detach kernel driver: %s", exc)

        try:
            # SET_CONFIGURATION resets endpoint state even when already active,
            # dropping the first HID report on some Voltronic USB adapters.
            self.dev.get_active_configuration()
        except usb.core.USBError:
            self.dev.set_configuration()

        usb.util.claim_interface(self.dev, 0)
        cfg = self.dev.get_active_configuration()
        for intf in cfg:
            for endpoint in intf:
                direction = usb.util.endpoint_direction(endpoint.bEndpointAddress)
                if direction == usb.util.ENDPOINT_OUT and self.ep_out is None:
                    self.ep_out = endpoint
                if direction == usb.util.ENDPOINT_IN and self.ep_in is None:
                    self.ep_in = endpoint
            if self.ep_in and self.ep_out:
                break

        if not self.ep_in:
            raise ValueError("Could not find IN endpoint")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if usb is None or self.dev is None:
            return
        try:
            usb.util.release_interface(self.dev, 0)
        except Exception:
            pass
        usb.util.dispose_resources(self.dev)

    def write(self, data: bytes) -> None:
        if self.ep_out:
            offset = 0
            while offset < len(data):
                chunk = data[offset : offset + 8]
                self.ep_out.write(chunk, self.timeout)
                offset += 8
                time.sleep(0.01)
            return

        offset = 0
        while offset < len(data):
            chunk = data[offset : offset + 8]
            self.dev.ctrl_transfer(0x21, 0x09, 0x200, 0, chunk, self.timeout)
            offset += 8
            time.sleep(0.01)

    def read_until(self, terminator: bytes = b"\r") -> bytes:
        if not self.ep_in:
            return b""
        result = b""
        started = time.time()
        timeout_sec = self.timeout / 1000.0
        while (time.time() - started) < timeout_sec:
            try:
                data = self.ep_in.read(8, 200)
                result += bytes(data)
                if terminator in result:
                    break
            except usb.core.USBError as exc:
                if getattr(exc, "errno", None) == 110:
                    continue
                raise
        return result

    def reset_input_buffer(self) -> None:
        return None

    def reset_output_buffer(self) -> None:
        return None


class SerialConnection:
    """Serial RS485/USB-serial connection for Axpert PI protocols."""

    def __init__(self, port: str = "/dev/ttyUSB0", baudrate: int = 2400, timeout: int = 5000):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self._serial = None

    def __enter__(self) -> "SerialConnection":
        if serial is None:  # pragma: no cover
            raise RuntimeError("pyserial is not installed")
        self._serial = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout / 1000.0,
            write_timeout=self.timeout / 1000.0,
        )
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass

    def write(self, data: bytes) -> None:
        if self._serial is None:
            raise RuntimeError("Serial connection is not open")
        self._serial.write(data)
        self._serial.flush()

    def read_until(self, terminator: bytes = b"\r") -> bytes:
        if self._serial is None:
            return b""
        return self._serial.read_until(terminator)

    def reset_input_buffer(self) -> None:
        if self._serial is not None:
            self._serial.reset_input_buffer()

    def reset_output_buffer(self) -> None:
        if self._serial is not None:
            self._serial.reset_output_buffer()


class AxpertProtocol:
    """Transport-independent protocol implementation."""

    def __init__(self, transport_factory=USBConnection, min_command_interval: float = 0.5):
        self._transport_factory = transport_factory
        self._lock = threading.Lock()
        self._last_command_time = 0.0
        self._min_command_interval = min_command_interval

    def _get_crc(self, cmd: str | bytes) -> bytes:
        crc = 0
        data = bytearray(cmd, "utf8") if isinstance(cmd, str) else bytearray(cmd)
        for byte in data:
            crc ^= byte << 8
            for _ in range(8):
                if crc & 0x8000:
                    crc = ((crc << 1) ^ 0x1021) & 0xFFFF
                else:
                    crc = (crc << 1) & 0xFFFF
        low = crc & 0xFF
        high = (crc >> 8) & 0xFF
        if low in (0x28, 0x0D, 0x0A):
            low += 1
        if high in (0x28, 0x0D, 0x0A):
            high += 1
        return bytes([high, low])

    def send_command(self, command: str) -> str:
        with self._lock:
            elapsed = time.time() - self._last_command_time
            if elapsed < self._min_command_interval:
                time.sleep(self._min_command_interval - elapsed)

            for attempt in range(2):
                try:
                    with self._transport_factory(timeout=5000) as transport:
                        payload = command.encode() + self._get_crc(command) + b"\r"
                        transport.reset_input_buffer()
                        transport.reset_output_buffer()
                        transport.write(payload)
                        response = transport.read_until(b"\r")
                    if not response:
                        raise RuntimeError("No response from inverter")
                    if response.endswith(b"\r"):
                        response = response[:-1]
                    if response in (b"(ACK", b"ACK"):
                        return "ACK"
                    if response in (b"(NAK", b"NAK"):
                        if attempt == 0:
                            time.sleep(1)
                            continue
                        raise RuntimeError(f'Command "{command}" was rejected by the inverter (NAK)')
                    decoded = self._decode_response(command, response)
                    normalized = decoded.strip().upper()
                    if normalized == "ACK":
                        return "ACK"
                    if normalized == "NAK":
                        if attempt == 0:
                            time.sleep(1)
                            continue
                        raise RuntimeError(f'Command "{command}" was rejected by the inverter (NAK)')
                    return decoded
                except Exception:
                    if attempt == 1:
                        raise
                    time.sleep(0.5)
                finally:
                    self._last_command_time = time.time()
        raise RuntimeError("Unreachable protocol state")

    def _decode_response(self, command: str, response: bytes) -> str:
        if command in {"QPIGS", "QPIGS2"}:
            # HID pads the final report. Never parse a missing first report as
            # a clone layout: the remainder of grid frequency looks like volts.
            frame = response.split(b"\r", 1)[0]
            if len(frame) < 4 or not frame.startswith(b"("):
                raise RuntimeError(f"Incomplete {command} frame: missing start byte")
            data, crc = frame[:-2], frame[-2:]
            if self._get_crc(data) != crc:
                raise RuntimeError(f"Invalid {command} checksum; telemetry discarded")
            return data[1:].decode("ascii")
        valid_chars = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 (.-:")
        raw_data = response
        if len(response) > 2:
            standard_data = response[:-2]
            standard_crc = response[-2:]
            if self._get_crc(standard_data) == standard_crc:
                raw_data = standard_data
            else:
                for index in range(len(response) - 2, 0, -1):
                    candidate_data = response[:index]
                    candidate_crc = response[index : index + 2]
                    if all(byte in valid_chars for byte in candidate_data) and self._get_crc(candidate_data) == candidate_crc:
                        _LOGGER.debug("Smart CRC recovery used for %s at byte %d/%d", command, index, len(response))
                        raw_data = candidate_data
                        break
        decoded = raw_data.decode("iso-8859-1", errors="ignore").replace("\x00", "").strip()
        if "(" in decoded:
            decoded = decoded[decoded.find("(") + 1 :]
        return decoded
