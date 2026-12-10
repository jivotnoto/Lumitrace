"""Explicit, hash-confirmed import or rollback of approved accounting overlays."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from axpert_platform.backend.historical_savings import import_report, project_historical
from scripts.preview_savings_history import official_tariffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--confirm', help='Full SHA-256 of the approved report; required for writes')
    parser.add_argument('--actor', default='maintenance')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--apply', action='store_true')
    group.add_argument('--rollback', action='store_true')
    args = parser.parse_args()
    payload = args.report.read_bytes()
    report_hash = hashlib.sha256(payload).hexdigest()
    report = json.loads(payload)
    if (args.apply or args.rollback) and args.confirm != report_hash:
        parser.error('Write operations require --confirm with the full report SHA-256')
    if not args.database.is_file():
        parser.error('Database must already exist')
    if report.get('basis') != 'electrohold-official' or report.get('recorded_currency_label') != 'EUR':
        parser.error('Expected the approved EUR observed-only official preview')
    if not args.rollback:
        for record in report['records']:
            if record['used_tariffs'] != official_tariffs(record['date']):
                parser.error('Preview tariff configuration does not match verified official components')
    mode = 'rw' if args.apply or args.rollback else 'ro'
    with closing(sqlite3.connect(args.database.resolve().as_uri() + '?mode=' + mode, uri=True, timeout=10)) as db:
        if args.rollback:
            db.execute('BEGIN IMMEDIATE')
            try:
                count = db.execute('SELECT COUNT(*) FROM historical_savings_adjustments WHERE report_sha256=?', (report_hash,)).fetchone()[0]
                db.execute('DELETE FROM historical_savings_adjustments WHERE report_sha256=?', (report_hash,))
                db.execute('INSERT INTO audit_log(created_at,actor,action,status,details_json) VALUES (?,?,?,?,?)',
                    (datetime.now(UTC).isoformat(), args.actor, 'rollback_historical_savings', 'success',
                     json.dumps({'report_sha256': report_hash, 'days': count})))
                db.commit()
            except BaseException:
                db.rollback()
                raise
        else:
            for record in report['records']:
                row = db.execute('SELECT stats_json FROM daily_aggregates WHERE bucket_date=?', (record['date'],)).fetchone()
                if row is None:
                    raise ValueError('Missing original day: ' + record['date'])
                project_historical(json.loads(row[0]), {'record': record,
                    'source_sha256': record['source_stats_sha256'], 'report_sha256': report_hash})
            count = import_report(db, report, report_hash, args.actor) if args.apply else len(report['records'])
    print(json.dumps({'mode': 'apply' if args.apply else 'rollback' if args.rollback else 'dry_run',
                      'days': count, 'report_sha256': report_hash, 'original_daily_records_changed': False}))


if __name__ == '__main__':
    main()
