from axpert_platform.backend.bms_ble import BmsBluetoothService


def _jbd_frame(data: bytes) -> bytes:
    return bytes([0xDD, 0x03, 0x00, len(data)]) + data + b"\x00\x00\x77"


def test_jbd_basic_info_decodes_ntc_temperatures():
    data = bytearray(27)
    data[0:2] = int(52.34 * 100).to_bytes(2, "big")
    data[2:4] = int(-1.23 * 100).to_bytes(2, "big", signed=True)
    data[19] = 56
    data[21] = 16
    data[22] = 2
    data[23:25] = int((25.0 + 273.15) * 10).to_bytes(2, "big")
    data[25:27] = int((32.4 + 273.15) * 10).to_bytes(2, "big")

    metrics = BmsBluetoothService(db=None)._decode_jbd_basic_info(_jbd_frame(bytes(data)))

    assert metrics is not None
    assert metrics["battery_voltage"] == 52.34
    assert metrics["battery_capacity"] == 56
    assert metrics["battery_discharge_current"] == 1.23
    assert metrics["battery_temperature_sensor_count"] == 2
    assert metrics["battery_temperature_sensors"] == [25.0, 32.4]
    assert metrics["battery_temperature_min"] == 25.0
    assert metrics["battery_temperature_max"] == 32.4
    assert metrics["battery_temperature"] == 28.7
