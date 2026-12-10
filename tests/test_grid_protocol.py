import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from axpert_platform.core.protocol import AxpertProtocol, USBConnection


class GridProtocolTests(unittest.TestCase):
    def test_configured_usb_device_is_not_reset_on_each_command(self):
        endpoint = SimpleNamespace(bEndpointAddress=0x81)
        device = Mock()
        device.is_kernel_driver_active.return_value = False
        device.get_active_configuration.return_value = [[endpoint]]
        usb = SimpleNamespace(core=SimpleNamespace(find=Mock(return_value=device), USBError=RuntimeError),
                              util=Mock(ENDPOINT_IN=0x80, ENDPOINT_OUT=0))
        usb.util.endpoint_direction.return_value = 0x80
        with patch("axpert_platform.core.protocol.usb", usb):
            with USBConnection():
                pass
        device.set_configuration.assert_not_called()

    def test_unconfigured_usb_device_is_configured_once(self):
        endpoint = SimpleNamespace(bEndpointAddress=0x81)
        device = Mock()
        device.is_kernel_driver_active.return_value = False
        device.get_active_configuration.side_effect = [RuntimeError("unconfigured"), [[endpoint]]]
        usb = SimpleNamespace(core=SimpleNamespace(find=Mock(return_value=device), USBError=RuntimeError),
                              util=Mock(ENDPOINT_IN=0x80, ENDPOINT_OUT=0))
        usb.util.endpoint_direction.return_value = 0x80
        with patch("axpert_platform.core.protocol.usb", usb):
            with USBConnection():
                pass
        device.set_configuration.assert_called_once()

    def setUp(self):
        self.protocol = AxpertProtocol()
        self.data = b"(236.7 49.9 236.7 50.0 01041 00837 009 393 51.90 018 015 0044 03.9 252.3 00.00 00000 00010110 00 00 00992 010 0 00 0000"
        self.frame = self.data + self.protocol._get_crc(self.data) + b"\r\x00\x00"

    def test_complete_hid_frame_retains_voltage_and_frequency(self):
        decoded = self.protocol._decode_response("QPIGS", self.frame)
        self.assertTrue(decoded.startswith("236.7 49.9 "))

    def test_lost_first_hid_packet_is_not_9_point_9_volts(self):
        with self.assertRaisesRegex(RuntimeError, "missing start"):
            self.protocol._decode_response("QPIGS", self.frame[8:])

    def test_bad_checksum_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.protocol._decode_response("QPIGS", self.frame.replace(b"236.7", b"136.7", 1))

    def test_pv2_zero_is_valid_but_incomplete_reports_and_bad_crc_are_retried(self):
        data = b"(00.0 000.0 00000"
        frame = data + self.protocol._get_crc(data) + b"\r\x00\x00"
        self.assertEqual(self.protocol._decode_response("QPIGS2", frame), "00.0 000.0 00000")
        with self.assertRaisesRegex(RuntimeError, "missing start"):
            self.protocol._decode_response("QPIGS2", frame[8:])
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.protocol._decode_response("QPIGS2", frame.replace(b"00.0", b"01.0", 1))

    def test_incomplete_read_retries_without_any_setting_command(self):
        frames = iter([self.frame[8:], self.frame])
        commands = []
        class Transport:
            def __init__(self, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def reset_input_buffer(self): pass
            def reset_output_buffer(self): pass
            def write(self, payload): commands.append(payload)
            def read_until(self, *args): return next(frames)
        protocol = AxpertProtocol(transport_factory=Transport)
        with patch("axpert_platform.core.protocol.time.sleep"):
            self.assertTrue(protocol.send_command("QPIGS").startswith("236.7"))
        self.assertEqual(len(commands), 2)
        self.assertTrue(all(command.startswith(b"QPIGS") for command in commands))
