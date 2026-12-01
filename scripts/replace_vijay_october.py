"""Atomically replace Vijay's active October 2026 trips from the reviewed workbook.

Usage: DATABASE_URL=... python scripts/replace_vijay_october.py WORKBOOK [--apply]
The default is a read-only review. The apply path archives the old batch and
inserts the replacement, audit snapshots, and a summary log in one transaction.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, func, insert, select, text, update

from src.pnl_report import branch_pnl_summary
from src.request_store import (
    REQUEST_METADATA_COLUMNS, activity_logs, balance_payments, billtee_payments,
    record_revisions, requests, upi_payments,
)
from src.vijay_finance import project_vijay_records
from src.vijay_october_replacement import (
    DIESEL_TOTAL, MARKER, REPAIR_TOTAL, REVENUE_TOTAL, RTGS_TOTAL, TRIP_COUNT,
    prepare_replacement,
)


START = dt.date(2026, 10, 1)
END = dt.date(2026, 10, 31)
OLD_COUNT = 998


def _json(value):
    return json.dumps(value, default=str)


def _chunks(values, size=120):
    for index in range(0, len(values), size):
        yield values[index:index + size]


def _insert_many(conn, table, values):
    for chunk in _chunks(values):
        conn.execute(insert(table), chunk)


def _old_rows(conn, lock=False):
    query = select(*REQUEST_METADATA_COLUMNS).where(
        requests.c.created_by == 'Vijay', requests.c.trip_date.between(START, END),
        requests.c.report_scope != 'Expense', requests.c.status != 'Cancelled',
        requests.c.is_archived.is_(False),
    ).order_by(requests.c.id)
    if lock:
        query = query.with_for_update()
    return [dict(row) for row in conn.execute(query).mappings()]


def _assert_old_scope(conn, old):
    if len(old) != OLD_COUNT or any(row['report_scope'] != 'DTR' or row['status'] != 'Verified' for row in old):
        raise ValueError(f'Expected exactly {OLD_COUNT} active verified Vijay October trips; found {len(old)}. No change made.')
    numbers = [row['request_number'] for row in old]
    for table in (balance_payments, upi_payments, billtee_payments):
        linked = conn.execute(select(func.count()).select_from(table).where(table.c.request_number.in_(numbers))).scalar_one()
        if linked:
            raise ValueError(f'{linked} linked payment rows need review before replacing trips. No change made.')
    existing = conn.execute(select(func.count()).select_from(requests).where(requests.c.batch_id == MARKER)).scalar_one()
    if existing:
        raise ValueError('This replacement batch already exists. No change made.')


def _revision(row, source):
    return {'request_number': row['request_number'], 'batch_id': row.get('batch_id'),
            'report_scope': row['report_scope'], 'snapshot': _json(row),
            'change_source': source, 'edited_by': 'Sid'}


def _prepared_insert(payload, id_number, timestamp):
    values = dict(payload)
    values.update(id=id_number, request_number=f'REQ-202610-{id_number:06d}',
                  created_at=timestamp, updated_at=timestamp)
    for key in ('rtgs_data', 'dtr_data'):
        values[key] = _json(values[key])
    return values


def _verify_report(trips, expenses):
    projected = project_vijay_records(trips)
    direct = [{**row, 'categories': json.loads(row['dtr_data']).get('categories', {})}
              for row in expenses]
    branch = branch_pnl_summary(projected, direct)[0]
    expected = {'Branch': 'Andheri', 'Total Revenue': float(REVENUE_TOTAL),
                'Diesel': float(DIESEL_TOTAL), 'R & M': float(REPAIR_TOTAL),
                'Expense': 3561171.0, 'Profit': 1289365.0}
    for field, value in expected.items():
        if branch[field] != value:
            raise ValueError(f'P&L verification failed for {field}: {branch[field]!r} != {value!r}')
    return branch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    url = os.environ.get('DATABASE_URL')
    if not url or not url.startswith(('postgres://', 'postgresql://', 'postgresql+psycopg://')):
        parser.error('A PostgreSQL DATABASE_URL is required')
    url = url.replace('postgres://', 'postgresql+psycopg://').replace('postgresql://', 'postgresql+psycopg://')
    digest = hashlib.sha256(args.workbook.read_bytes()).hexdigest()
    trips, expenses = prepare_replacement(args.workbook)
    print(f'Workbook sha256: {digest}')
    print(f'Prepared {len(trips)} trips, {len(expenses)} repair expenses; '
          f'revenue ₹{REVENUE_TOTAL}, diesel ₹{DIESEL_TOTAL}, RTGS ₹{RTGS_TOTAL}, repairs ₹{REPAIR_TOTAL}')
    engine = create_engine(url, pool_pre_ping=True, connect_args={
        'prepare_threshold': None, 'connect_timeout': 10,
        'options': '-c statement_timeout=120000 -c lock_timeout=10000',
    })
    if not args.apply:
        with engine.connect() as conn:
            old = _old_rows(conn)
            _assert_old_scope(conn, old)
        print(f'Dry run passed: {len(old)} active old trips can be replaced.')
        return

    with engine.begin() as conn:
        old = _old_rows(conn, lock=True)
        _assert_old_scope(conn, old)
        timestamp = dt.datetime.now()
        _insert_many(conn, record_revisions, [_revision(row, 'before_oct2026_replace') for row in old])
        old_ids = [row['id'] for row in old]
        for group in _chunks(old_ids, 400):
            conn.execute(update(requests).where(requests.c.id.in_(group)).values(
                status='Cancelled', is_archived=True, updated_at=timestamp,
            ))
        _insert_many(conn, record_revisions, [_revision({**row, 'status': 'Cancelled',
            'is_archived': True, 'updated_at': timestamp}, 'oct2026_replaced') for row in old])

        payloads = [*trips, *expenses]
        ids = conn.execute(text("select nextval(pg_get_serial_sequence('dtr_requests','id')) "
                                "from generate_series(1,:count)"), {'count': len(payloads)}).scalars().all()
        prepared = [_prepared_insert(payload, id_number, timestamp)
                    for payload, id_number in zip(payloads, ids)]
        _insert_many(conn, requests, prepared[:len(trips)])
        _insert_many(conn, requests, prepared[len(trips):])
        inserted = [dict(row) for row in conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
            requests.c.batch_id == MARKER)).mappings()]
        if len(inserted) != len(payloads):
            raise ValueError('Inserted row count differs from the prepared workbook. Transaction rolled back.')
        _insert_many(conn, record_revisions, [_revision(row, 'oct2026_imported') for row in inserted])
        conn.execute(insert(activity_logs).values(user_name='Sid', action='Replaced Vijay October',
            request_number='', details=_json({'source_sha256': digest, 'old_trips': len(old),
                'new_trips': len(trips), 'repair_expenses': len(expenses), 'batch_id': MARKER})))

        active = [row for row in inserted if not row['is_archived'] and row['status'] == 'Verified']
        saved_trips = [row for row in active if row['report_scope'] == 'DTR']
        saved_expenses = [row for row in active if row['report_scope'] == 'Expense']
        if len(saved_trips) != TRIP_COUNT or len(saved_expenses) != 23 or not all(row['rtgs_done'] for row in active):
            raise ValueError('Saved count or Sent status mismatch. Transaction rolled back.')
        for field, expected in (('revenue', REVENUE_TOTAL), ('diesel_advance', DIESEL_TOTAL),
                                ('rtgs_advance', RTGS_TOTAL)):
            actual = sum(Decimal(str(row[field] or 0)) for row in saved_trips)
            if actual != expected:
                raise ValueError(f'{field} total mismatch: {actual} != {expected}. Transaction rolled back.')
        if sum(Decimal(str(row['amount'])) for row in saved_expenses) != REPAIR_TOTAL:
            raise ValueError('Direct repair expense total mismatch. Transaction rolled back.')
        branch = _verify_report(saved_trips, saved_expenses)
        active_old = conn.execute(select(func.count()).select_from(requests).where(
            requests.c.id.in_(old_ids), requests.c.is_archived.is_(False))).scalar_one()
        if active_old:
            raise ValueError('Old Vijay trips are still active. Transaction rolled back.')
        print(f'Committed replacement: {len(saved_trips)} trips and {len(saved_expenses)} repairs; '
              f'Andheri P&L revenue ₹{branch["Total Revenue"]:.2f}, '
              f'expense ₹{branch["Expense"]:.2f}, profit ₹{branch["Profit"]:.2f}.')


if __name__ == '__main__':
    main()
