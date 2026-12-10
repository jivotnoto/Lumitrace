"""Prepare net-savings comparisons from an OFFLINE backup; never apply them."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from axpert_platform.backend.savings import accounting_record
from axpert_platform.backend.tariffs import calculate_grid_import_cost


def official_tariffs(day):
    local_date = date.fromisoformat(day)
    if not date(2026, 1, 1) <= local_date <= date(2027, 6, 30):
        raise ValueError('Date outside verified EUR tariff coverage')
    vat = Decimal('1.20')
    if local_date < date(2026, 7, 1):
        day_price = Decimal('.24406') * vat / Decimal('1.95583')
        night_price = Decimal('.14438') * vat / Decimal('1.95583')
    else:
        day_price = Decimal('.12854') * vat
        night_price = Decimal('.07660') * vat
    summer = 4 <= local_date.month <= 10
    start, end = ('07:00', '23:00') if summer else ('06:00', '22:00')
    return {'enabled': True, 'currency': 'EUR', 'timezone': 'Europe/Sofia', 'vat_included': True,
            'periods': [{'id': 'day', 'label': 'Day', 'start': start, 'end': end, 'price_per_kwh': float(day_price)},
                        {'id': 'night', 'label': 'Night', 'start': end, 'end': start, 'price_per_kwh': float(night_price)}]}


def preview_day(day, stats, history, timezone, official=False):
    periods = []
    for key, item in stats.get('grid_import_tariff_breakdown', {}).items():
        price = item.get('price_per_kwh')
        minimum = item.get('min_price_per_kwh', price)
        maximum = item.get('max_price_per_kwh', price)
        if minimum is None or minimum != maximum or not math.isfinite(float(minimum)):
            raise ValueError('Missing or ambiguous historical tariff prices')
        periods.append({'id': key, 'label': item.get('label', key), 'start': item['start'],
                        'end': item['end'], 'price_per_kwh': minimum})
    if not periods or len(history) < 2:
        raise ValueError('Insufficient saved tariff or raw reading coverage')
    invalid_points = set()
    for index, point in enumerate(history):
        for key in ('grid_power', 'ac_output_active_power'):
            value = point['metrics'].get(key)
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                if not official:
                    raise ValueError('Missing or invalid raw ' + key)
                invalid_points.add(index)
    stamps = [datetime.fromisoformat(p['collected_at']) for p in history]
    observed_seconds = 0.0
    excluded_seconds = 0.0
    integration_history = history
    if official:
        integration_history = []
        for index, point in enumerate(history):
            valid = index not in invalid_points and not point['stale']
            previous_valid = index > 0 and index - 1 not in invalid_points and not history[index - 1]['stale']
            seconds = (stamps[index] - stamps[index - 1]).total_seconds() if index else 0
            contiguous = valid and previous_valid and 0 < seconds <= 300
            if not contiguous:
                # A separator prevents pairwise integration from connecting
                # valid readings across missing/stale samples or long outages.
                integration_history.append({'collected_at': None})
                excluded_seconds += max(seconds, 0)
            else:
                observed_seconds += seconds
            if valid:
                integration_history.append(point)
        if observed_seconds <= 0:
            raise ValueError('No valid contiguous intervals to price')
    config = official_tariffs(day) if official else {'enabled': True, 'timezone': timezone.key, 'periods': periods}
    result = calculate_grid_import_cost(integration_history, config, timezone)
    if not result['pricing_complete']:
        raise ValueError('Raw intervals are not fully covered by saved tariffs')
    difference = round(result['total_cost'] - stats['grid_import_cost'], 4)
    gaps = [(b - a).total_seconds() for a, b in zip(stamps, stamps[1:])]
    local_date = date.fromisoformat(day)
    day_seconds = (datetime.combine(local_date + timedelta(days=1), time.min, timezone).astimezone(UTC)
                   - datetime.combine(local_date, time.min, timezone).astimezone(UTC)).total_seconds()
    return {'date': day, 'source_stats_sha256': hashlib.sha256(json.dumps(stats, sort_keys=True).encode()).hexdigest(),
        'original_gross_estimate': stats['estimated_savings'], 'recorded_grid_cost': stats['grid_import_cost'],
        'reconstructed_grid_cost': result['total_cost'], 'grid_cost_difference': difference,
        'load_baseline': result['estimated_cost_without_local_supply'],
        'net_estimate': round(result['estimated_cost_without_local_supply'] - (result['total_cost'] if official else stats['grid_import_cost']), 4),
        'reconstruction_valid': True, 'repriced': official, 'used_tariffs': config,
        'observed_seconds': round(observed_seconds, 3) if official else None,
        'excluded_internal_seconds': round(excluded_seconds, 3) if official else None,
        'calendar_day_seconds': day_seconds,
        'observed_day_percent': round(observed_seconds / day_seconds * 100, 3) if official else None,
        'missing_raw_readings': len(invalid_points),
        'accounting': accounting_record(result), 'raw_readings': len(history),
        'saved_sample_count': stats.get('sample_count'),
        'stale_readings': sum(p['stale'] for p in history),
        'gaps_over_5_minutes': sum(g > 300 for g in gaps), 'largest_gap_seconds': round(max(gaps, default=0), 2),
        'cost_reconciles': abs(difference) <= .0002}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup-database', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--timezone', default='Europe/Sofia')
    parser.add_argument('--basis', choices=('stored', 'electrohold-official'), default='stored')
    parser.add_argument('--from-date', default='2026-04-20')
    parser.add_argument('--before', default='2026-11-18', help='Exclusive end date')
    args = parser.parse_args()
    source = args.backup_database.resolve()
    if (source.name == 'axpert.db' and source.parent.name == 'data') or args.output.resolve() == source:
        parser.error('Use an isolated backup, never the live database')
    timezone = ZoneInfo(args.timezone)
    if args.basis == 'electrohold-official' and args.timezone != 'Europe/Sofia':
        parser.error('Official Electrohold preview requires Europe/Sofia')
    with closing(sqlite3.connect(source.as_uri() + '?immutable=1', uri=True)) as db:
        daily = db.execute('SELECT bucket_date,stats_json FROM daily_aggregates WHERE bucket_date >= ? AND bucket_date < ? ORDER BY bucket_date',
                           (date.fromisoformat(args.from_date).isoformat(), date.fromisoformat(args.before).isoformat())).fetchall()
        saved_config = db.execute("SELECT value FROM settings WHERE key='grid_import_tariffs'").fetchone()
        original_currency = json.loads(saved_config[0]).get('currency') if saved_config else None
    records = []
    for day, payload in daily:
        local_date = date.fromisoformat(day)
        start = datetime.combine(local_date, time.min, timezone).astimezone(UTC)
        end = datetime.combine(local_date + timedelta(days=1), time.min, timezone).astimezone(UTC)
        with closing(sqlite3.connect(source.as_uri() + '?immutable=1', uri=True)) as db:
            rows = db.execute('SELECT collected_at,metrics_json,stale FROM samples WHERE collected_at >= ? AND collected_at < ? ORDER BY collected_at,id',
                              (start.isoformat(), end.isoformat())).fetchall()
        history = [{'collected_at': stamp, 'metrics': json.loads(metrics), 'stale': bool(stale)} for stamp, metrics, stale in rows]
        try:
            record = preview_day(day, json.loads(payload), history, timezone, args.basis == 'electrohold-official')
        except (ValueError, KeyError, TypeError) as exc:
            record = {'date': day, 'error': str(exc), 'cost_reconciles': False}
        records.append(record)
        if len(records) % 20 == 0:
            print(json.dumps({'previewed_days': len(records), 'latest': day}), flush=True)
    ready = [r for r in records if (r.get('reconstruction_valid') if args.basis == 'electrohold-official' else r['cost_reconciles'])]
    summary = {'days': len(records), 'eligible_days': len(ready),
        'original_grid_cost_matches': sum(bool(r['cost_reconciles']) for r in records),
        'blocked_days': len(records) - len(ready),
        'original_gross_reconciled_days': round(sum(r['original_gross_estimate'] for r in ready), 4),
        'net_reconciled_days': round(sum(r['net_estimate'] for r in ready), 4),
        'days_with_stale_readings': sum(bool(r.get('stale_readings')) for r in ready),
        'days_with_long_gaps': sum(bool(r.get('gaps_over_5_minutes')) for r in ready),
        'days_with_sample_count_difference': sum(r['raw_readings'] != r['saved_sample_count'] for r in ready)}
    report = {'mode': 'preview_only', 'basis': args.basis, 'official_interval_policy': 'non-stale finite readings, max gap 300 seconds; no extrapolation',
              'currency_for_official_estimates': 'EUR',
              'recorded_currency_label': original_currency,
              'production_modified': False, 'source': str(source),
              'timezone': args.timezone, 'summary': summary, 'records': records}
    with args.output.open('x') as output:
        args.output.chmod(0o600)
        json.dump(report, output, indent=2)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
