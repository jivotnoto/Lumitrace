from axpert_platform.core.device_config import InverterDeviceConfig, device_capabilities, load_device_config
from axpert_platform.core.inverter_factory import create_inverter_client


def test_load_device_config_defaults_on_invalid_json() -> None:
    config = load_device_config("not-json")
    assert config.driver == "axpert_usb"
    assert config.source == "usb"


def test_load_device_config_normalizes_bounds() -> None:
    config = load_device_config(
        {
            "driver": "modbus_rtu",
            "model": "easun_smg_ii",
            "baud_rate": -1,
            "slave_id": 999,
            "max_register_batch": 10000,
            "tcp_protocol": "invalid",
        }
    )
    assert config.driver == "modbus_rtu"
    assert config.baud_rate == 9600
    assert config.slave_id == 1
    assert config.max_register_batch == 256
    assert config.tcp_protocol == "auto"


def test_factory_returns_axpert_for_default_driver() -> None:
    config = InverterDeviceConfig(driver="axpert_usb").normalized()
    client = create_inverter_client(config)
    assert client.__class__.__name__ == "AxpertClient"


def test_axpert_rs485_defaults_to_rs485_source() -> None:
    config = InverterDeviceConfig(driver="axpert_rs485", source="").normalized()
    assert config.source == "rs485"
    assert config.model == "axpert_pi30_rs485"


def test_axpert_rs232_defaults_to_rs232_source() -> None:
    config = InverterDeviceConfig(driver="axpert_rs232", source="").normalized()
    assert config.source == "rs232"
    assert config.model == "axpert_pi30_rs232"


def test_factory_returns_axpert_client_for_axpert_rs485() -> None:
    config = InverterDeviceConfig(driver="axpert_rs485", serial_port="/dev/ttyUSB0", baud_rate=2400).normalized()
    client = create_inverter_client(config)
    assert client.__class__.__name__ == "AxpertClient"


def test_capabilities_expose_model_defaults() -> None:
    caps = device_capabilities()
    assert caps["model_defaults"]["axpert_pi30_rs485"]["baud_rate"] == 2400
    assert caps["model_defaults"]["axpert_pi30_rs232"]["baud_rate"] == 2400
    assert "axpert_rs232" in caps["drivers"]
