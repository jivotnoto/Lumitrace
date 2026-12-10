import unittest

from axpert_platform.core.models import InverterStaticInfo
from axpert_platform.core.parser import (
    add_derived_metrics,
    build_snapshot,
    normalize_firmware,
    normalize_model_name,
    normalize_warnings,
    parse_general_status,
    parse_rated_information,
)


class ParserTests(unittest.TestCase):
    def test_parse_general_status_extracts_core_metrics(self) -> None:
        raw = "000.0 00.0 230.0 50.0 0046 0002 000 371 53.20 001 080 0026 0001 089.9 53.13 00000 00110110 00 00 00123"
        parsed = parse_general_status(raw)
        add_derived_metrics(parsed)
        self.assertEqual(parsed["grid_voltage"], 0.0)
        self.assertEqual(parsed["ac_output_voltage"], 230.0)
        self.assertEqual(parsed["battery_capacity"], 80)
        self.assertEqual(parsed["pv_power"], 123.0)
        self.assertIn("grid_power", parsed)

    def test_parse_general_status_supports_clone_layout(self) -> None:
        raw = "0.0 230.1 50.0 00713 00469 006 399 52.80 011 086 0035 05.3 223.8 00.00 00000 00010110 00 00 01193 010 0 00 0000"
        parsed = parse_general_status(raw)
        add_derived_metrics(parsed)
        self.assertIsNone(parsed["grid_voltage"])
        self.assertIsNone(parsed["grid_frequency"])
        self.assertEqual(parsed["ac_output_voltage"], 230.1)
        self.assertEqual(parsed["ac_output_active_power"], 469)
        self.assertEqual(parsed["pv_power"], 1193.0)

    def test_parse_general_status_preserves_decimal_battery_capacity_when_reported(self) -> None:
        raw = "000.0 00.0 230.0 50.0 0046 0002 000 371 53.20 001 044.6 0026 0001 089.9 53.13 00000 00110110 00 00 00123"
        parsed = parse_general_status(raw)
        self.assertEqual(parsed["battery_capacity"], 44.6)

    def test_parse_rated_information_extracts_config_values(self) -> None:
        raw = "230.0 50.0 230.0 50.0 5000 5000 48.0 54.0 42.0 42.0 56.4 54.0 2 60 120 01 02 03 00 10"
        parsed = parse_rated_information(raw)
        self.assertEqual(parsed["battery_cutoff_voltage"], 42.0)
        self.assertEqual(parsed["battery_bulk_voltage"], 56.4)
        self.assertEqual(parsed["ac_input_range"], "01")
        self.assertEqual(parsed["charger_source_priority"], "03")
        self.assertEqual(parsed["machine_type"], "10")

    def test_parse_rated_information_supports_shifted_clone_layout(self) -> None:
        raw = "7.8 230.0 50.0 47.8 11000 11000 48.0 50.0 44.0 53.8 53.4 2 050 080 0 2 2 6 01 0 0 53.0 0 1 480 0 130"
        parsed = parse_rated_information(raw)
        self.assertEqual(parsed["battery_cutoff_voltage"], 44.0)
        self.assertEqual(parsed["battery_bulk_voltage"], 53.8)
        self.assertEqual(parsed["battery_float_voltage"], 53.4)
        self.assertEqual(parsed["battery_type"], "2")
        self.assertEqual(parsed["max_ac_charging_current"], 50)
        self.assertEqual(parsed["max_charging_current"], 80)
        self.assertEqual(parsed["machine_type"], "01")
        self.assertEqual(parsed["battery_redischarge_voltage"], 53.0)
        self.assertEqual(parsed["max_battery_discharge_current"], 130)

    def test_normalizers_and_snapshot(self) -> None:
        static_info = InverterStaticInfo(
            firmware_version=normalize_firmware("VERFW:00052.30"),
            model_id="041",
            model_name=normalize_model_name("041"),
        )
        snapshot = build_snapshot({"status_binary": "00110110", "pv_power": 10}, static_info, warnings="00000000", mode="L")
        self.assertEqual(snapshot.static_info.model_name, "Axpert SE 5.5K")
        self.assertEqual(snapshot.alerts.mode, "L")
        self.assertEqual(snapshot.to_dict()["alerts"]["warnings"], "00000000")
        self.assertEqual(normalize_firmware("0078.11\u0081\u008b"), "0078.11")
        self.assertEqual(normalize_warnings("00000000000000000000000000000<\u008e"), "00000000000000000000000000000")


if __name__ == "__main__":
    unittest.main()
