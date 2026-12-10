import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from axpert_platform.backend.db import Database
from axpert_platform.backend.poller import PollingService
from axpert_platform.backend.savings import NET_SAVINGS_EFFECTIVE_DATE
from axpert_platform.backend.tariffs import calculate_grid_import_cost, normalize_grid_import_tariff_config


TZ = ZoneInfo("Europe/Sofia")
CONFIG = normalize_grid_import_tariff_config({"enabled": True, "currency": "BGN", "timezone": "Europe/Sofia", "periods": [
    {"id": "day", "label": "Day", "start": "07:00", "end": "22:00", "price_per_kwh": .30},
    {"id": "night", "label": "Night", "start": "22:00", "end": "07:00", "price_per_kwh": .15},
]})


def point(day, hour, grid, load):
    stamp = datetime.fromisoformat(f"{day}T{hour}:00:00").replace(tzinfo=TZ)
    return {"collected_at": stamp.isoformat(), "metrics": {"grid_power": grid, "ac_output_active_power": load},
            "alerts": {}, "stale": False}


def cycle(day="2026-11-18", delivered=9000, house_night=0):
    # Duplicate transition timestamps represent an exact step, not a fictitious
    # hours-long interpolation between disconnected night/day observations.
    return [point(day, "06", 10000 + house_night, house_night), point(day, "07", 10000 + house_night, house_night),
            point(day, "07", 0, delivered), point(day, "08", 0, delivered)]


class NetSavingsMathTests(unittest.TestCase):
    def test_grid_charge_is_an_expense_and_not_an_inflated_baseline(self):
        result = calculate_grid_import_cost(cycle()[:2], CONFIG, TZ)
        self.assertEqual(result["total_cost"], 1.5)
        self.assertEqual(result["estimated_cost_without_local_supply"], 0)
        self.assertEqual(result["estimated_savings"], -1.5)
        self.assertEqual(result["gross_avoided_grid_cost"], 0)
        self.assertEqual(result["grid_excess_cost"], 1.5)

    def test_night_to_day_round_trip_deducts_charge_cost_once_including_losses(self):
        result = calculate_grid_import_cost(cycle(), CONFIG, TZ)
        self.assertEqual(result["total_grid_import_kwh"], 10)
        self.assertEqual(result["priced_load_kwh"], 9)
        self.assertEqual(result["estimated_cost_without_local_supply"], 2.7)
        self.assertEqual(result["gross_avoided_grid_cost"], 2.7)
        self.assertEqual(result["estimated_savings"], 1.2)
        tariffs = {item["id"]: item for item in result["tariffs"]}
        self.assertEqual(tariffs["night"]["savings"], -1.5)
        self.assertEqual(tariffs["day"]["savings"], 2.7)

    def test_household_night_load_is_not_deducted_twice(self):
        result = calculate_grid_import_cost(cycle(house_night=1000), CONFIG, TZ)
        self.assertEqual(result["total_cost"], 1.65)
        self.assertEqual(result["estimated_cost_without_local_supply"], 2.85)
        self.assertEqual(result["estimated_savings"], 1.2)

    def test_grid_only_load_has_no_savings(self):
        result = calculate_grid_import_cost([point("2026-11-18", "12", 1000, 1000), point("2026-11-18", "13", 1000, 1000)], CONFIG, TZ)
        self.assertEqual(result["estimated_savings"], 0)

    def test_pv_battery_charge_is_not_a_separate_saving_before_load_is_supplied(self):
        rows = [point("2026-11-18", "10", 0, 0), point("2026-11-18", "11", 0, 0),
                point("2026-11-18", "11", 0, 2000), point("2026-11-18", "12", 0, 2000)]
        rows[0]["metrics"].update(pv_total_power=3000, battery_charge_power=3000)
        rows[1]["metrics"].update(pv_total_power=3000, battery_charge_power=3000)
        result = calculate_grid_import_cost(rows, CONFIG, TZ)
        self.assertEqual(result["estimated_savings"], .6)

    def test_missing_night_price_does_not_make_grid_charging_appear_free(self):
        config = {**CONFIG, "periods": CONFIG["periods"][:1]}
        result = calculate_grid_import_cost(cycle(), config, TZ)
        self.assertFalse(result["pricing_complete"])
        self.assertIsNone(result["estimated_savings"])
        self.assertEqual(result["unpriced_grid_import_kwh"], 10)
        self.assertEqual(result["estimated_savings_priced_only"], 2.7)


class NetSavingsStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "test.db")
        self.db.initialize()
        self.db.set_setting("automation_night_tariff", {"timezone": "Europe/Sofia"})
        self.db.set_setting("grid_import_tariffs", CONFIG)
        self.poller = PollingService(Mock(), self.db, Mock(), Mock(), 2)

    def save(self, day):
        stats = self.poller._build_daily_stats(cycle(day))
        self.db.upsert_daily_aggregate(day, stats)
        return stats

    def test_new_daily_record_has_net_metadata_and_legacy_fields_stay_rollback_safe(self):
        stored = self.save(NET_SAVINGS_EFFECTIVE_DATE)
        self.assertEqual(stored["estimated_savings"], 2.7)
        self.assertEqual(stored["estimated_cost_without_local_supply"], 4.2)
        self.assertEqual(stored["cost_accounting"]["baseline_cost"], 2.7)
        before = self.db.get_daily_aggregates()
        view = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertEqual(view["costs"]["estimated_savings"], 1.2)
        self.assertEqual(view["costs"]["estimated_cost_without_local_supply"], 2.7)
        self.assertEqual(view["costs"]["total_cost"], 1.5)
        self.assertEqual(self.db.get_daily_aggregates(), before)

    def test_old_amount_is_labelled_legacy_without_reading_samples_or_rewriting_it(self):
        stored = self.save("2026-11-17")
        self.assertNotIn("cost_accounting", stored)
        before = self.db.get_daily_aggregates()
        self.db.get_samples_between = Mock(side_effect=AssertionError("Do not reconstruct history"))
        self.db.iter_samples_between = Mock(side_effect=AssertionError("Do not scan raw samples"))
        view = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertIsNone(view["costs"]["estimated_savings"])
        self.assertEqual(view["costs"]["legacy_gross_savings"], 2.7)
        self.assertEqual(view["costs"]["coverage"]["legacy_days"], 1)
        self.assertEqual(self.db.get_daily_aggregates(), before)

    def test_mixed_month_never_adds_old_gross_to_new_net(self):
        self.save("2026-11-17")
        self.save("2026-11-18")
        view = self.poller.get_statistics_view(period="monthly", points=1, include_battery_history=False)
        costs = view["costs"]
        self.assertIsNone(costs["estimated_savings"])
        self.assertEqual(costs["legacy_gross_savings"], 2.7)
        self.assertEqual(costs["net_savings_new_method_days"], 1.2)
        self.assertEqual(costs["total_cost"], 3.0)
        self.assertEqual(costs["coverage"], {"total_days": 2, "net_days": 1, "legacy_days": 1, "unpriced_days": 0})

    def test_new_method_month_sums_money_not_averages_or_whole_currency_units(self):
        self.save("2026-11-18")
        self.save("2026-11-19")
        view = self.poller.get_statistics_view(period="monthly", include_battery_history=False)
        self.assertEqual(view["costs"]["estimated_savings"], 2.4)
        self.assertEqual(view["costs"]["grid_excess_cost"], 3)
        self.assertEqual(view["costs"]["gross_avoided_grid_cost"], 5.4)

    def test_price_configuration_change_does_not_reprice_saved_days(self):
        self.save("2026-11-18")
        before = self.db.get_daily_aggregates()
        self.db.set_setting("grid_import_tariffs", {**CONFIG, "periods": [{**p, "price_per_kwh": 9.99} for p in CONFIG["periods"]]})
        view = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertEqual(view["costs"]["estimated_savings"], 1.2)
        self.assertEqual(view["costs"]["total_cost"], 1.5)
        self.assertEqual(self.db.get_daily_aggregates(), before)

    def test_missing_prices_remain_unknown_in_grouped_new_method_views(self):
        self.db.set_setting("grid_import_tariffs", {**CONFIG, "periods": CONFIG["periods"][:1]})
        self.save("2026-11-18")
        self.save("2026-11-19")
        for period in ("daily", "monthly"):
            result = self.poller.get_statistics_view(period=period, points=2, include_battery_history=False)
            self.assertIsNone(result["costs"]["estimated_savings"])
            self.assertIsNone(result["costs"]["net_savings_new_method_days"])
            self.assertEqual(result["costs"]["coverage"]["unpriced_days"], 2)

    def test_legacy_projection_does_not_trigger_any_historical_backfill(self):
        self.save("2026-11-17")
        before = self.db.get_daily_aggregates()
        self.db.upsert_daily_aggregate = Mock(side_effect=AssertionError("No rewrite of legacy amounts"))
        result = self.poller.get_statistics_view(points=1, include_battery_history=False)
        self.assertEqual(result["costs"]["legacy_gross_savings"], 2.7)
        self.assertEqual(self.db.get_daily_aggregates(), before)
