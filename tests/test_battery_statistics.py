import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

from axpert_platform.backend.battery_statistics import BATTERY_FIELDS, aggregate_battery_stats, analyze_battery_history
from axpert_platform.backend.db import Database
from axpert_platform.backend.poller import PollingService


def sample(stamp, discharge=0, charge=0, soc=50, stale=False):
    return {"collected_at": stamp, "stale": stale, "metrics": {
        "battery_discharge_power": discharge, "battery_charge_power": charge,
        "battery_discharge_current": discharge / 50, "battery_voltage": 50,
        "battery_capacity": soc,
    }}


class BatteryAnalysisTests(unittest.TestCase):
    def test_preserves_short_spike_exact_time_soc_and_energy(self):
        history = [
            sample("2026-10-10T08:00:00+00:00", 1000, soc=46),
            sample("2026-10-10T08:00:10+00:00", 8000, soc=44.6),
            sample("2026-10-10T08:00:20+00:00", 1000, soc=44),
        ]
        result = analyze_battery_history(history, detail=True, threshold_w=2000)
        self.assertEqual(result["summary"]["discharged_kwh"], 0.025)
        self.assertEqual(result["summary"]["battery_soc_min"], 44)
        self.assertEqual(result["matching_intervals"], 1)
        peak = result["high_discharge_intervals"][0]
        self.assertEqual(peak["discharge_peak_w"], 8000)
        self.assertEqual(peak["discharge_peak_soc"], 44.6)
        self.assertEqual(peak["discharge_peak_at"], history[1]["collected_at"])

    def test_stale_readings_and_long_gaps_do_not_create_energy(self):
        history = [sample("2026-10-10T08:00:00+00:00", 1000),
                   sample("2026-10-10T08:00:10+00:00", 99999, stale=True),
                   sample("2026-10-10T08:00:20+00:00", 1000),
                   sample("2026-10-10T09:00:20+00:00", 1000)]
        result = analyze_battery_history(history, detail=True)
        self.assertEqual(result["summary"]["discharged_kwh"], 0)
        self.assertEqual(result["summary"]["battery_discharge_peak_w"], 1000)
        self.assertEqual(result["coverage"]["gap_seconds"], 3600)

    def test_native_and_ten_second_resolution_retain_spike_detail(self):
        history = [sample("2026-10-10T08:00:01+00:00", 1000), sample("2026-10-10T08:00:05+00:00", 8000), sample("2026-10-10T08:00:12+00:00", 3000)]
        native = analyze_battery_history(history, detail=True, resolution_seconds=0)
        grouped = analyze_battery_history(history, detail=True, resolution_seconds=10)
        self.assertEqual(len(native["series"]), 3)
        self.assertEqual(len(grouped["series"]), 2)
        self.assertEqual(grouped["series"][0]["discharge_peak_w"], 8000)
        self.assertEqual(grouped["series"][0]["discharge_peak_at"], history[1]["collected_at"])

    def test_unknown_soc_is_not_zero_and_recorded_currents_can_derive_power(self):
        row = sample("2026-10-10T08:00:00+00:00", 1000, soc=None)
        del row["metrics"]["battery_discharge_power"]
        result = analyze_battery_history([row])
        self.assertEqual(result["battery_discharge_peak_w"], 1000)
        self.assertIsNone(result["battery_soc_min"])
        self.assertEqual(analyze_battery_history([sample(row["collected_at"], soc=0)])["battery_soc_min"], 0)

    def test_grouping_keeps_maximum_and_its_timestamp_not_average(self):
        first = analyze_battery_history([sample("2026-10-01T08:00:00+00:00", 8000, soc=0)])
        second = analyze_battery_history([sample("2026-10-02T08:00:00+00:00", 2000, soc=90)])
        grouped = aggregate_battery_stats([first, second])
        self.assertEqual(grouped["battery_discharge_peak_w"], 8000)
        self.assertEqual(grouped["battery_discharge_peak_at"], first["battery_discharge_peak_at"])
        self.assertEqual(grouped["battery_soc_min"], 0)
        self.assertEqual(grouped["battery_soc_max"], 90)


class BatteryHistoryStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "test.db")
        self.db.initialize()
        self.poller = PollingService(Mock(), self.db, Mock(), Mock(), 2)

    def tearDown(self):
        self.temp.cleanup()

    def test_legacy_detail_enrichment_preserves_all_stored_totals_and_prices(self):
        rows = [sample("2026-10-10T08:00:00+00:00", 1000), sample("2026-10-10T08:01:00+00:00", 8000)]
        for row in rows:
            self.db.store_sample(row["collected_at"], row["metrics"], {}, False)
        legacy = self.poller._build_daily_stats(rows)
        self.assertEqual(legacy["battery_history"]["battery_discharge_peak_w"], 8000)
        legacy.pop("battery_history")
        for key in BATTERY_FIELDS:
            legacy.pop(key, None)
        legacy["battery_discharge_kwh"] = 99.123
        legacy["grid_import_cost"] = 42.99
        self.db.upsert_daily_aggregate("2026-10-10", legacy)
        before = self.db.get_daily_aggregates()
        result = self.poller.get_statistics_view(date_from="2026-10-10", date_to="2026-10-10")
        self.assertEqual(result["battery"]["battery_discharge_peak_w"], 8000)
        self.assertEqual(result["battery"]["discharged_kwh"], 99.123)
        self.assertEqual(result["costs"]["total_cost"], 42.99)
        self.assertEqual(self.db.get_daily_aggregates(), before)
        monthly = self.poller.get_statistics_view(period="monthly", points=1)
        self.assertEqual(monthly["buckets"][0]["stats"]["battery_discharge_peak_w"], 8000)

    def test_sofia_dst_days_have_real_23_and_25_hour_timelines(self):
        for stamp in ("2026-03-29T08:00:00+00:00", "2026-10-25T08:00:00+00:00"):
            row = sample(stamp)
            self.db.store_sample(stamp, row["metrics"], {}, False)
        spring = self.poller.get_battery_day("2026-03-29", resolution_seconds=60)
        autumn = self.poller.get_battery_day("2026-10-25", resolution_seconds=60)
        self.assertEqual(len(spring["series"]), 23 * 60)
        self.assertEqual(len(autumn["series"]), 25 * 60)
        self.assertEqual(autumn["summary"]["battery_soc_min"], 50)

    def test_energy_view_skips_battery_enrichment_and_raw_history(self):
        row = sample("2026-10-10T08:00:00+00:00", 8000)
        stats = self.poller._build_daily_stats([row])
        stats.pop("battery_history")
        stats["battery_discharge_kwh"] = 42.125
        self.db.upsert_daily_aggregate("2026-10-10", stats)
        before = self.db.get_daily_aggregates()
        self.poller._enrich_battery_history = Mock(side_effect=AssertionError("Battery enrichment must be opt-in"))
        self.db.iter_samples_between = Mock(side_effect=AssertionError("No raw battery scan"))
        result = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertFalse(result["battery_history_included"])
        self.assertIsNone(result["battery"])
        self.assertEqual(result["totals"]["battery_discharge"], 42.125)
        self.poller._enrich_battery_history.assert_not_called()
        self.db.iter_samples_between.assert_not_called()
        self.assertEqual(self.db.get_daily_aggregates(), before)

    def test_lightweight_view_preserves_already_saved_peak_fields_for_exports(self):
        stats = self.poller._build_daily_stats([sample("2026-10-10T08:00:00+00:00", 8000)])
        self.db.upsert_daily_aggregate("2026-10-10", stats)
        self.poller._enrich_battery_history = Mock(side_effect=AssertionError("No raw reconstruction"))
        result = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertEqual(result["buckets"][0]["stats"]["battery_discharge_peak_w"], 8000)
        self.poller._enrich_battery_history.assert_not_called()

    def test_missing_day_returns_unknown_soc_without_an_empty_full_day_series(self):
        result = self.poller.get_battery_day("2026-10-10")
        self.assertEqual(result["series"], [])
        self.assertIsNone(result["summary"]["battery_soc_min"])

    def test_large_native_day_switches_to_peak_preserving_ten_second_view(self):
        start = datetime(2026, 10, 10, 0, 0, tzinfo=UTC)
        self.db.iter_samples_between = Mock(side_effect=lambda *_: (
            sample((start + timedelta(seconds=i)).isoformat(), 8000 if i == 5 else 1000) for i in range(20001)
        ))
        result = self.poller.get_battery_day("2026-10-10", resolution_seconds=0)
        self.assertEqual(result["resolution_seconds"], 10)
        self.assertIn("20,000", result["resolution_note"])
        self.assertEqual(result["summary"]["battery_discharge_peak_w"], 8000)
