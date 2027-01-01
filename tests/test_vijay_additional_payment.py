from datetime import date
import json

import pytest

from src.entry_duplicates import trip_data
from src.request_store import RequestStore
from src.vijay_additional_payment import available_trips, save_payment
from src.vijay_finance import project_vijay_records, reportable_rtgs_advance


def trip(store, owner='Vijay', scope='DTR', **extra):
    return store.create({
        'created_by': owner, 'report_scope': scope, 'trip_date': date(2026, 12, 24),
        'vehicle_number': 'MH48AG8552', 'revenue': 1000, 'status': 'Verified',
        'dtr_data': {'Toll Expense': 50, 'LR Status': 'Received'}, **extra,
    })


def event(kind, amount, rows):
    return {'kind': kind, 'amount': amount, 'trips': [
        {'id': row['request_number'], 'version': str(row['updated_at'])} for row in rows
    ]}


def test_split_audit_and_no_rtgs_queue(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'payments.db'}")
    first, second = trip(store, rtgs_advance=10), trip(store)
    other, expense = trip(store, 'Ajit'), trip(store, scope='Expense')
    rows, before_balance, before_upi, _ = store.dashboard_snapshot()
    targets = available_trips(rows)
    assert set(targets) == {first, second}
    with pytest.raises(ValueError):
        save_payment(store, 'Ajit', targets, event('rtgs', 10001, [targets[first]]))
    count = save_payment(store, 'Vijay', targets, event('rtgs', 10001, [targets[second], targets[first]]))
    assert count == 2
    assert float(store.get(first)['rtgs_advance']) == 60
    assert float(store.get(second)['rtgs_advance']) == 50.01
    assert reportable_rtgs_advance(store.get(first)) == 10
    assert reportable_rtgs_advance(store.get(second)) == 0
    rows, balances, upi, logs = store.dashboard_snapshot(include_logs=True)
    assert balances == before_balance and upi == before_upi
    assert len([log for log in logs if 'vijay_additional_payment' in json.dumps(log, default=str)]) == 2
    assert not store.get(other)['rtgs_advance'] and not store.get(expense)['rtgs_advance']


def test_trip_expenses_and_stale_bulk_save_rolls_back(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'payments.db'}")
    first, second = trip(store), trip(store)
    snapshot, *_ = store.dashboard_snapshot()
    targets = available_trips(snapshot)
    save_payment(store, 'Vijay', targets, event('unloading', 12000, [targets[second]]))
    with pytest.raises(ValueError):
        save_payment(store, 'Vijay', targets, event('diesel', 20000, list(targets.values())))
    assert not store.get(first)['diesel_advance']
    revised = store.get(second)
    assert trip_data(revised)['Unloading Expense'] == 120
    assert trip_data(revised)['LR Status'] == 'Received'
    assert float(revised['amount']) == project_vijay_records([revised])[0]['amount'] == 170
    save_payment(store, 'Vijay', {second: revised}, event('toll', 0, [revised]))
    assert float(store.get(second)['balance_amount']) == 880
