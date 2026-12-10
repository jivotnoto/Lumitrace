"""Approved, reversible accounting overlays; original daily records stay intact."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS historical_savings_adjustments (
    bucket_date TEXT PRIMARY KEY,
    source_sha256 TEXT NOT NULL,
    report_sha256 TEXT NOT NULL,
    record_json TEXT NOT NULL,
    original_stats_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL
);
"""


def stats_digest(stats):
    return hashlib.sha256(json.dumps(stats, sort_keys=True).encode()).hexdigest()


def validate_record(record):
    if record.get('reconstruction_valid') is not True or record.get('repriced') is not True:
        raise ValueError('Only successful official-price reconstructions can be imported')
    for key in ('reconstructed_grid_cost', 'load_baseline', 'observed_seconds', 'calendar_day_seconds'):
        value = record.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError('Invalid historical field: ' + key)
    if not 0 < record['observed_seconds'] <= record['calendar_day_seconds']:
        raise ValueError('Invalid observation coverage')
    net = record.get('net_estimate')
    if isinstance(net, bool) or not isinstance(net, (int, float)) or not math.isfinite(net) or abs(net - round(record['load_baseline'] - record['reconstructed_grid_cost'], 4)) > .00011:
        raise ValueError('Net estimate does not reconcile')
    accounting = record.get('accounting') or {}
    if accounting.get('version') != 2 or not isinstance(accounting.get('tariffs'), dict):
        raise ValueError('Missing versioned tariff accounting')
    if abs(float(accounting['baseline_cost']) - record['load_baseline']) > .00011:
        raise ValueError('Baseline does not reconcile')
    for key in ('grid_excess_cost', 'priced_load_kwh', 'unpriced_load_kwh'):
        value = accounting.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError('Invalid accounting field: ' + key)


def _balance(items, field, total):
    residual = round(total - sum(item[field] for item in items), 4)
    if abs(residual) > .0003:
        raise ValueError('Tariff rounding exceeds expected precision')
    largest = max(items, key=lambda item: item[field])
    largest[field] = round(largest[field] + residual, 4)
    if largest[field] < 0:
        raise ValueError('Negative reconciled tariff amount')


def project_historical(stats, adjustment):
    record = adjustment['record']
    if stats_digest(stats) != adjustment['source_sha256']:
        raise ValueError('Original daily record changed since preview')
    validate_record(record)
    source = stats['grid_import_tariff_breakdown']
    mapping = {}
    for key, item in source.items():
        kind = 'day' if item['start'] < item['end'] else 'night'
        if kind in mapping:
            raise ValueError('Ambiguous original day/night tariff mapping')
        mapping[kind] = str(key)
    if set(mapping) != {'day', 'night'}:
        raise ValueError('Original day/night tariffs are incomplete')
    tariffs = []
    for period in record['used_tariffs']['periods']:
        kind = period['id']
        detail = record['accounting']['tariffs'][kind]
        for value in detail.values():
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('Invalid tariff accounting')
        tariffs.append({**period, 'id': mapping[kind],
            'baseline_cost': float(detail['baseline_cost']),
            'cost': round(float(detail['baseline_cost']) - float(detail['savings']), 4),
            'grid_excess_cost': float(detail['grid_excess_cost'])})
    _balance(tariffs, 'cost', record['reconstructed_grid_cost'])
    _balance(tariffs, 'baseline_cost', record['load_baseline'])
    _balance(tariffs, 'grid_excess_cost', record['accounting']['grid_excess_cost'])
    for item in tariffs:
        item['savings'] = round(item['baseline_cost'] - item['cost'], 4)
        item['gross_savings'] = round(item['savings'] + item['grid_excess_cost'], 4)
        # The preview retains 4-decimal monetary components. kWh here are
        # approximate display quantities; original energy counters are unchanged.
        item['kwh'] = round(item['cost'] / item['price_per_kwh'], 3)
        item['saved_kwh'] = round(item['gross_savings'] / item['price_per_kwh'], 3)
        item['min_price_per_kwh'] = item['max_price_per_kwh'] = item['price_per_kwh']
        item['schedule_ranges'] = [f"{item['start']} - {item['end']}"]
    result = dict(stats)
    result.update({
        'estimated_savings': record['net_estimate'],
        'estimated_cost_without_local_supply': record['load_baseline'],
        'grid_import_cost': record['reconstructed_grid_cost'],
        'grid_import_tariff_breakdown': {item['id']: item for item in tariffs},
        'grid_import_priced_kwh': round(sum(item['kwh'] for item in tariffs), 3),
        'grid_import_unpriced_kwh': 0,
        'gross_avoided_grid_cost': round(record['net_estimate'] + record['accounting']['grid_excess_cost'], 4),
        'grid_excess_cost': record['accounting']['grid_excess_cost'],
        'original_gross_estimate': stats['estimated_savings'],
        'original_grid_import_cost': stats['grid_import_cost'],
        'savings_days_known': 1, 'savings_days_legacy': 0, 'savings_days_unpriced': 0,
        'savings_adjusted_days': 1,
        'savings_observed_seconds': record['observed_seconds'],
        'savings_calendar_seconds': record['calendar_day_seconds'],
        'net_savings_new_method_days': record['net_estimate'],
        'legacy_gross_savings': 0, 'unpriced_load_kwh': 0,
        'savings_accounting': {'version': 3, 'currency': 'EUR', 'report_sha256': adjustment['report_sha256'],
                               'method': 'official_observed_only', 'partial_estimate': True},
    })
    return result


def import_report(connection, report, report_sha256, actor):
    if report.get('basis') != 'electrohold-official' or report.get('recorded_currency_label') != 'EUR':
        raise ValueError('Expected the approved EUR official-tariff preview')
    if report.get('official_interval_policy') != 'non-stale finite readings, max gap 300 seconds; no extrapolation':
        raise ValueError('Expected the approved observed-only policy')
    records = report['records']
    dates = [r['date'] for r in records]
    if len(dates) != len(set(dates)) or not dates:
        raise ValueError('Duplicate or empty import')
    if any(day < '2026-04-20' or day > '2026-11-25' for day in dates):
        raise ValueError('Import is outside the approved historical window')
    connection.execute('BEGIN IMMEDIATE')
    try:
        protected = {table: connection.execute(f'SELECT * FROM {table} ORDER BY 1').fetchall()
                     for table in ('daily_aggregates', 'users', 'settings', 'sessions')}
        bounds = [connection.execute('SELECT id FROM samples ORDER BY id LIMIT 1').fetchone(),
                  connection.execute('SELECT id FROM samples ORDER BY id DESC LIMIT 1').fetchone()]
        connection.execute(SCHEMA)
        prepared = []
        for record in records:
            row = connection.execute('SELECT stats_json FROM daily_aggregates WHERE bucket_date=?', (record['date'],)).fetchone()
            if row is None:
                raise ValueError('Missing original daily record: ' + record['date'])
            adjustment = {'record': record, 'source_sha256': record['source_stats_sha256'], 'report_sha256': report_sha256}
            project_historical(json.loads(row[0]), adjustment)
            previous = connection.execute('SELECT report_sha256 FROM historical_savings_adjustments WHERE bucket_date=?', (record['date'],)).fetchone()
            if previous and previous[0] != report_sha256:
                raise ValueError('A different import already exists for ' + record['date'])
            prepared.append((record['date'], adjustment['source_sha256'], report_sha256, json.dumps(record), row[0], datetime.now(UTC).isoformat(), actor))
        connection.executemany('INSERT OR IGNORE INTO historical_savings_adjustments VALUES (?,?,?,?,?,?,?)', prepared)
        for table, original in protected.items():
            if connection.execute(f'SELECT * FROM {table} ORDER BY 1').fetchall() != original:
                raise ValueError('Protected original records changed: ' + table)
        if bounds != [connection.execute('SELECT id FROM samples ORDER BY id LIMIT 1').fetchone(),
                      connection.execute('SELECT id FROM samples ORDER BY id DESC LIMIT 1').fetchone()]:
            raise ValueError('Original raw sample bounds changed')
        connection.execute('INSERT INTO audit_log(created_at,actor,action,status,details_json) VALUES (?,?,?,?,?)',
            (datetime.now(UTC).isoformat(), actor, 'import_historical_savings', 'success', json.dumps({'report_sha256': report_sha256, 'days': len(records)})))
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return len(records)
