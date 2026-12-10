import copy
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from axpert_platform.backend.db import Database
from axpert_platform.backend.historical_savings import import_report, project_historical
from axpert_platform.backend.poller import PollingService
from scripts.preview_savings_history import preview_day


class HistoricalSavingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / 'test.db')
        self.db.initialize()
        self.db.set_setting('automation_night_tariff', {'timezone': 'Europe/Sofia'})
        self.db.set_setting('grid_import_tariffs', {'currency': 'EUR', 'timezone': 'Europe/Sofia', 'periods': [
            {'id': 'day', 'label': 'Day', 'start': '07:00', 'end': '23:00', 'price_per_kwh': .15425},
            {'id': 'night', 'label': 'Night', 'start': '23:00', 'end': '07:00', 'price_per_kwh': .09192}]})
        self.poller = PollingService(Mock(), self.db, Mock(), Mock(), 2)
        self.records = []
        for day in ('2026-06-01', '2026-07-01'):
            points = [{'collected_at': f'{day}T{stamp}:00+03:00',
                       'metrics': {'grid_power': grid, 'ac_output_active_power': load}, 'alerts': {}, 'stale': False}
                      for stamp, grid, load in [('06:00', 1000, 0), ('06:01', 1000, 0), ('12:00', 0, 2000), ('12:01', 0, 2000)]]
            stats = self.poller._build_daily_stats(points)
            self.db.upsert_daily_aggregate(day, stats)
            self.records.append(preview_day(day, stats, points, ZoneInfo('Europe/Sofia'), official=True))
        self.report = {'basis': 'electrohold-official', 'recorded_currency_label': 'EUR',
            'official_interval_policy': 'non-stale finite readings, max gap 300 seconds; no extrapolation',
            'records': self.records}
        self.sha = hashlib.sha256(json.dumps(self.report).encode()).hexdigest()

    def apply(self, report=None):
        with self.db.connect() as db:
            return import_report(db, report or self.report, self.sha, 'test')

    def test_import_preserves_all_originals_and_newer_data(self):
        self.db.upsert_daily_aggregate('2026-11-26', {'sample_count': 987, 'untouched': 123})
        before = self.db.get_daily_aggregates()
        self.apply()
        self.assertEqual(self.db.get_daily_aggregates(), before)
        self.assertEqual(len(self.db.get_historical_savings('2026-01-01', '2027-01-01')), 2)
        view = self.poller.get_statistics_view(date_from='2026-06-01', date_to='2026-07-01', include_battery_history=False)
        self.assertAlmostEqual(view['costs']['estimated_savings'], sum(r['net_estimate'] for r in self.records), places=4)
        self.assertEqual(view['costs']['historical_adjustment']['days'], 2)
        self.assertLess(view['costs']['historical_adjustment']['coverage_percent'], 100)
        self.assertEqual(view['costs']['currency'], 'EUR')

    def test_source_change_aborts_whole_import(self):
        stats = self.db.get_daily_aggregates()[1]['stats']
        self.db.upsert_daily_aggregate('2026-07-01', {**stats, 'sample_count': 12345})
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.db.get_historical_savings('2026-01-01', '2027-01-01'), {})

    def test_duplicate_import_is_idempotent(self):
        self.apply()
        self.apply()
        self.assertEqual(len(self.db.get_historical_savings('2026-01-01', '2027-01-01')), 2)

    def test_newer_dates_are_never_imported(self):
        report = copy.deepcopy(self.report)
        report['records'][0]['date'] = '2026-11-26'
        with self.assertRaises(ValueError):
            self.apply(report)

    def test_corrupt_money_cannot_be_imported(self):
        report = copy.deepcopy(self.report)
        report['records'][0]['net_estimate'] = 9999
        with self.assertRaises(ValueError):
            self.apply(report)

    def test_monthly_yearly_rollups_sum_money_and_observed_seconds(self):
        self.apply()
        for period in ('monthly', 'yearly'):
            view = self.poller.get_statistics_view(period=period, include_battery_history=False)
            h = view['costs']['historical_adjustment']
            self.assertEqual(h['days'], 2)
            self.assertEqual(h['observed_seconds'], 240)
            self.assertAlmostEqual(view['costs']['total_cost'], sum(r['reconstructed_grid_cost'] for r in self.records), places=4)
            self.assertAlmostEqual(sum(t['cost'] for t in view['costs']['tariffs']), view['costs']['total_cost'], places=4)

    def test_changed_source_falls_back_instead_of_using_stale_overlay(self):
        self.apply()
        row = self.db.get_daily_aggregates()[0]
        self.db.upsert_daily_aggregate(row['bucket_date'], {**row['stats'], 'sample_count': 111})
        view = self.poller.get_statistics_view(date_from=row['bucket_date'], date_to=row['bucket_date'], include_battery_history=False)
        self.assertEqual(view['costs']['historical_adjustment_conflicts'], 1)
        self.assertIsNone(view['costs']['estimated_savings'])

    def test_tariff_ledger_balances_and_original_energy_is_unchanged(self):
        self.apply()
        row = self.db.get_daily_aggregates()[0]
        adjustment = self.db.get_historical_savings(row['bucket_date'], row['bucket_date'])[row['bucket_date']]
        projected = project_historical(row['stats'], adjustment)
        self.assertEqual(projected['load_consumed_kwh'], row['stats']['load_consumed_kwh'])
        self.assertAlmostEqual(sum(t['cost'] for t in projected['grid_import_tariff_breakdown'].values()), projected['grid_import_cost'], places=4)

    def test_preserved_history_currency_does_not_follow_current_config(self):
        self.apply()
        self.db.set_setting('grid_import_tariffs', {'currency': 'BGN'})
        view = self.poller.get_statistics_view(include_battery_history=False)
        self.assertEqual(view['costs']['currency'], 'EUR')

    def test_mixed_currencies_do_not_produce_a_combined_money_total(self):
        self.apply()
        stats = copy.deepcopy(self.db.get_daily_aggregates()[0]['stats'])
        stats['cost_accounting'] = self.records[0]['accounting']
        self.db.upsert_daily_aggregate('2026-11-26', stats)
        self.db.set_setting('grid_import_tariffs', {'currency': 'BGN'})
        costs = self.poller.get_statistics_view(include_battery_history=False)['costs']
        self.assertTrue(costs['currency_mismatch'])
        self.assertIsNone(costs['estimated_savings'])
        self.assertIsNone(costs['total_cost'])

    def test_cli_import_and_rollback_preserve_original_daily_records(self):
        report_path = Path(self.temp.name) / 'preview.json'
        report_path.write_text(json.dumps(self.report))
        sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
        args = [sys.executable, '-m', 'scripts.import_savings_history', '--database', str(self.db.path),
                '--report', str(report_path), '--confirm', sha]
        before = self.db.get_daily_aggregates()
        subprocess.run(args + ['--apply'], check=True, capture_output=True)
        subprocess.run(args + ['--rollback'], check=True, capture_output=True)
        self.assertEqual(self.db.get_daily_aggregates(), before)
        self.assertFalse(self.db.get_historical_savings('2026-01-01', '2027-01-01'))
