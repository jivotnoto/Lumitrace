import copy
import unittest
from zoneinfo import ZoneInfo

from scripts.preview_savings_history import official_tariffs, preview_day


class SavingsPreviewTests(unittest.TestCase):
    def setUp(self):
        self.stats = {'estimated_savings': 2.7, 'grid_import_cost': 1.5, 'sample_count': 4,
            'grid_import_tariff_breakdown': {
                'day': {'start': '07:00', 'end': '22:00', 'price_per_kwh': .3,
                        'min_price_per_kwh': .3, 'max_price_per_kwh': .3},
                'night': {'start': '22:00', 'end': '07:00', 'price_per_kwh': .15,
                          'min_price_per_kwh': .15, 'max_price_per_kwh': .15}}}
        self.history = [{'collected_at': f'2026-11-17T{hour}:00:00+02:00',
                         'metrics': {'grid_power': grid, 'ac_output_active_power': load}, 'stale': False}
                        for hour, grid, load in [('06', 10000, 0), ('07', 10000, 0), ('07', 0, 9000), ('08', 0, 9000)]]

    def preview(self):
        return preview_day('2026-11-17', self.stats, self.history, ZoneInfo('Europe/Sofia'))

    def test_uses_saved_prices_and_does_not_mutate_original_totals(self):
        original = copy.deepcopy(self.stats)
        result = self.preview()
        self.assertTrue(result['cost_reconciles'])
        self.assertEqual(result['net_estimate'], 1.2)
        self.assertEqual(result['original_gross_estimate'], 2.7)
        self.assertEqual(self.stats, original)

    def test_grid_cost_mismatch_blocks_conversion(self):
        self.stats['grid_import_cost'] = 2
        self.assertFalse(self.preview()['cost_reconciles'])

    def test_ambiguous_prices_are_not_guessed(self):
        self.stats['grid_import_tariff_breakdown']['night']['min_price_per_kwh'] = .10
        with self.assertRaises(ValueError):
            self.preview()

    def test_missing_raw_load_is_not_treated_as_zero(self):
        del self.history[0]['metrics']['ac_output_active_power']
        with self.assertRaises(ValueError):
            self.preview()

    def test_stale_and_gaps_are_reported_not_hidden(self):
        self.history[0]['stale'] = True
        result = self.preview()
        self.assertEqual(result['stale_readings'], 1)
        self.assertEqual(result['gaps_over_5_minutes'], 2)

    def test_official_july_change_uses_components_not_average_percentage(self):
        before = official_tariffs('2026-06-30')['periods']
        after = official_tariffs('2026-07-01')['periods']
        self.assertAlmostEqual(before[0]['price_per_kwh'], .24406 * 1.2 / 1.95583)
        self.assertAlmostEqual(before[1]['price_per_kwh'], .14438 * 1.2 / 1.95583)
        self.assertAlmostEqual(after[0]['price_per_kwh'], .154248)
        self.assertAlmostEqual(after[1]['price_per_kwh'], .09192)

    def test_seasonal_pricing_is_calendar_based_and_independent_of_charging(self):
        self.assertEqual(official_tariffs('2026-10-31')['periods'][1]['start'], '23:00')
        winter = official_tariffs('2026-11-01')['periods'][1]
        self.assertEqual((winter['start'], winter['end']), ('22:00', '06:00'))

    def test_repriced_net_subtracts_repriced_import_not_old_cost(self):
        for point, stamp in zip(self.history, ['06:00:00', '06:00:30', '07:00:00', '07:00:30']):
            point['collected_at'] = '2026-11-17T' + stamp + '+02:00'
        result = preview_day('2026-11-17', self.stats, self.history, ZoneInfo('Europe/Sofia'), official=True)
        self.assertAlmostEqual(result['net_estimate'], result['load_baseline'] - result['reconstructed_grid_cost'], places=4)
        self.assertEqual(result['recorded_grid_cost'], 1.5)

    def test_official_preview_excludes_stale_missing_and_long_gap_intervals(self):
        rows = []
        for stamp, grid, load, stale in [('06:00', 1000, 0, False), ('06:01', 1000, 0, False),
                ('12:00', 0, 10000, False), ('12:01', None, 10000, True),
                ('12:02', 0, 10000, False), ('12:03', 0, 10000, False)]:
            rows.append({'collected_at': '2026-11-17T' + stamp + ':00+02:00',
                         'metrics': {'grid_power': grid, 'ac_output_active_power': load}, 'stale': stale})
        result = preview_day('2026-11-17', self.stats, rows, ZoneInfo('Europe/Sofia'), official=True)
        self.assertEqual(result['observed_seconds'], 120)
        self.assertEqual(result['missing_raw_readings'], 1)
        self.assertEqual(result['net_estimate'], .0231)

    def test_official_preview_does_not_report_zero_for_no_usable_intervals(self):
        for point in self.history:
            point['stale'] = True
        with self.assertRaises(ValueError):
            preview_day('2026-11-17', self.stats, self.history, ZoneInfo('Europe/Sofia'), official=True)
