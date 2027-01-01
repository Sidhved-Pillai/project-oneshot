"""Vijay's Additional Payment screen and trip-only updates."""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy.exc import SQLAlchemyError

from .entry_duplicates import trip_data
from .invoice_display import dtr_invoice_text
from .vijay_finance_v2 import BOOKED_RTGS, vijay_finance_summary


_component = components.declare_component(
    'vijay_additional_payment', path=str(Path(__file__).with_name('vijay_additional_payment_component')),
)
FIELDS = {
    'unloading': ('Unloading Expense', None),
    'toll': ('Toll Expense', None),
    'rtgs': ('RTGS ADVANCE', 'rtgs_advance'),
    'diesel': ('Diesel Adv.', 'diesel_advance'),
}
BULK = {'rtgs', 'diesel'}
MAX_PAISE = 99_999_999_900


def paise(value):
    try:
        amount = Decimal(str(value or 0))
        return int((amount * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if amount.is_finite() else 0
    except (InvalidOperation, ValueError):
        return 0


def available_trips(rows):
    return {row['request_number']: row for row in rows
            if row.get('created_by') == 'Vijay' and row.get('report_scope') in {'DTR', 'Both'}
            and row.get('status') != 'Cancelled' and not row.get('is_archived')
            and row.get('request_number') and row.get('trip_date') and row.get('updated_at')}


def trip_values(row, raw):
    return {kind: paise(row.get(column) if column else raw.get(field))
            for kind, (field, column) in FIELDS.items()}


def payment_payload(row):
    raw = trip_data(row)
    return {
        'id': row['request_number'], 'version': str(row['updated_at']),
        'invoice': dtr_invoice_text(row.get('invoice_number') or raw.get('Invoice No.')) or '—',
        'date': str(row['trip_date'])[:10], 'vehicle': row.get('vehicle_number') or '',
        'origin': row.get('from_location') or '', 'destination': row.get('to_location') or '',
        'customer': raw.get('Customer Name') or row.get('company_name') or '',
        'freight': paise(row.get('revenue')), **trip_values(row, raw),
    }


def payment_changes(row, kind, share):
    raw = dict(trip_data(row))
    amounts = trip_values(row, raw)
    amounts[kind] = amounts[kind] + share if kind in BULK else share
    field, column = FIELDS[kind]
    rupees = amounts[kind] / 100
    raw[field] = rupees
    if kind == 'rtgs':
        previously_booked = paise(raw.get(BOOKED_RTGS))
        original = amounts[kind] - share
        raw[BOOKED_RTGS] = (min(original, previously_booked) + share) / 100
    modes = [item.strip() for item in (row.get('payment_mode') or '').split(',') if item.strip()]
    mode = {'unloading': 'Unloading Expense', 'toll': 'Toll Expense', 'rtgs': 'RTGS', 'diesel': 'Diesel'}[kind]
    modes = [item for item in modes if item != mode]
    if rupees:
        modes.append(mode)
    repairs = paise(raw.get('Repairs & Maintenance')) if raw.get('_vijay_workbook') else 0
    finance = vijay_finance_summary(
        row.get('revenue'), row.get('upi'), amounts['diesel'] / 100,
        row.get('cash_advance'), amounts['rtgs'] / 100,
        (amounts['toll'] + amounts['unloading'] + repairs) / 100, raw.get('Billtee'),
    )
    total, advance, balance = (round(finance[key], 2) for key in ('total_expense', 'total_advance', 'profit_loss'))
    raw.update({'Total Adv.': advance, 'Balance Amt.': balance})
    changes = {'amount': total, 'total_advance': advance, 'balance_amount': balance,
               'payment_mode': ', '.join(modes), 'dtr_data': raw}
    if column:
        changes[column] = rupees
    return changes


def save_payment(store, user, trips, event):
    kind, amount, targets = (event.get(key) for key in ('kind', 'amount', 'trips'))
    if user != 'Vijay':
        raise ValueError('Additional Payment is available to Vijay only.')
    if (not isinstance(kind, str) or kind not in FIELDS or type(amount) is not int
            or not 0 <= amount <= MAX_PAISE or (kind in BULK and amount == 0)):
        raise ValueError('Enter a valid payment amount.')
    if not isinstance(targets, list) or not 1 <= len(targets) <= 1000 or (kind not in BULK and len(targets) != 1):
        raise ValueError('Select up to 1,000 trips for a bulk payment.')
    versions, changes = {}, {}
    each, remainder = divmod(amount, len(targets))
    for index, target in enumerate(targets):
        if not isinstance(target, dict) or not isinstance(number := target.get('id'), str) or number in versions:
            raise ValueError('Select distinct trips.')
        trip = trips.get(number)
        if not trip or str(trip['updated_at']) != target.get('version'):
            raise ValueError('A selected trip changed or is unavailable. Review the refreshed trip list and try again.')
        versions[number] = trip['updated_at']
        share = each + (index < remainder)
        if share or kind not in BULK:
            changes[number] = payment_changes(trip, kind, share)
    # Use a stable lock order while preserving the allocation order from the preview.
    return store.update_many(sorted(changes.items()), 'vijay_additional_payment', user, expected_versions=versions)


def render_additional_payment(store, user, rows):
    if user != 'Vijay':
        return
    trips = available_trips(rows)
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    response_key = 'vijay_additional_payment_response'
    response = st.session_state.get(response_key) or {}
    result = _component(
        rows=[payment_payload(row) for row in trips.values()],
        start=today.replace(day=1).isoformat(), end=today.isoformat(),
        response=response, key='vijay_additional_payment', default=None,
    )
    if not isinstance(result, dict):
        return
    nonce = result.get('nonce')
    if not isinstance(nonce, str) or not 1 <= len(nonce) <= 100 or nonce == response.get('nonce'):
        return
    try:
        count = save_payment(store, user, trips, result)
    except (ValueError, SQLAlchemyError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else 'Could not save the payment. Review the records before trying again.'
        response = {'nonce': nonce, 'error': message}
    else:
        response = {'nonce': nonce, 'message': f'Payment saved on {count} trip{"s" if count != 1 else ""}.'}
    st.session_state[response_key] = response
    st.rerun()
