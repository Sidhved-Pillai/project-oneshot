from decimal import Decimal
from pathlib import Path

from src.pnl_report import branch_pnl_summary
from src.vijay_october_replacement import allocate_cents, prepare_replacement


SOURCE = Path('/Users/sidhvedpillai/Downloads/Vijay record October-2026.xlsx')


def test_rounding_preserves_total_and_stays_within_one_paisa_per_trip():
    raw = [Decimal('1318.659388646288')] * 916
    values = allocate_cents(raw, Decimal('1207892.00'))
    assert sum(values) == Decimal('1207892.00')
    assert all(abs(value - source) < Decimal('0.01') for value, source in zip(values, raw))


def test_replacement_workbook_reconciles_trips_repairs_and_pnl():
    if not SOURCE.exists():
        return
    trips, expenses = prepare_replacement(SOURCE)
    assert len(trips) == 1036 and len(expenses) == 23
    assert sum(Decimal(str(row['diesel_advance'])) for row in trips) == Decimal('1354892.00')
    assert sum(Decimal(str(row['rtgs_advance'])) for row in trips) == Decimal('1934500.00')
    assert sum(Decimal(str(row['amount'])) for row in expenses) == Decimal('204413.00')
    assert not any(row['dtr_data']['Repairs & Maintenance'] for row in trips)
    assert all(row['rtgs_done'] for row in trips + expenses)
    report = branch_pnl_summary(trips, [{**row, 'categories': row['dtr_data']['categories']} for row in expenses])[0]
    assert (report['Total Revenue'], report['R & M'], report['Diesel'], report['Profit']) == (
        4850536.0, 204413.0, 1354892.0, 1289365.0,
    )
