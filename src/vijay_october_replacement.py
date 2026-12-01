"""Prepare the reviewed October 2026 Vijay replacement workbook for Records."""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from pathlib import Path

from .pnl_report import REPORT_EXPENSE_COLUMNS
from .text_normalization import canonical_location, canonical_vehicle_capacity
from .vehicle_normalization import canonical_vehicle_number
from .vijay_workbook import prepare_row, read_workbook


TRIP_COUNT = 1036
DIESEL_TOTAL = Decimal('1354892.00')
RTGS_TOTAL = Decimal('1934500.00')
REPAIR_TOTAL = Decimal('204413.00')
REVENUE_TOTAL = Decimal('4850536.00')
REPAIR_CATEGORY = 'Repair and maintenance'
MARKER = 'vijay-oct-2026-replacement-20261201'


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def allocate_cents(values, target):
    """Round each entry to paise while retaining the workbook's exact total."""
    raw = [Decimal(str(value or 0)) for value in values]
    if any(value < 0 for value in raw):
        raise ValueError('Negative payment values need review.')
    target_cents = int(target * 100)
    exact = [value * 100 for value in raw]
    cents = [int(value.to_integral_value(rounding=ROUND_DOWN)) for value in exact]
    remaining = target_cents - sum(cents)
    if remaining < 0 or remaining > len(cents):
        raise ValueError('Workbook total cannot be reconciled to individual paise.')
    order = sorted(range(len(cents)), key=lambda index: (-(exact[index] - cents[index]), index))
    for index in order[:remaining]:
        cents[index] += 1
    return [Decimal(value) / 100 for value in cents]


def prepare_replacement(path):
    path = Path(path)
    source = read_workbook(path.name, path.read_bytes())
    if len(source) != TRIP_COUNT:
        raise ValueError(f'Expected {TRIP_COUNT} trips, found {len(source)} workbook rows.')
    rows = []
    for item in source:
        cells = item['cells']
        if cells.get('Record Type') != 'Trip' or cells.get('Status', 'Verified') != 'Verified' or cells.get('Created By', 'Vijay') != 'Vijay':
            raise ValueError(f'{item["source"]}: expected a verified Vijay trip.')
        row = prepare_row(item)
        if row['date'].year != 2026 or row['date'].month != 10 or row['is_expense']:
            raise ValueError(f'{item["source"]}: trip must be in October 2026.')
        if row['ownership_type'] != 'Own' or row['branch'] != 'Andheri':
            raise ValueError(f'{item["source"]}: unexpected branch or ownership.')
        if row['lr_number'] != row['invoice_number']:
            raise ValueError(f'{item["source"]}: LR and invoice differ.')
        rows.append(row)
    invoices = [row['invoice_number'] for row in rows]
    if len(set(invoices)) != TRIP_COUNT:
        raise ValueError('Replacement workbook contains duplicate invoices.')

    diesel = allocate_cents([row['diesel_advance'] for row in rows], DIESEL_TOTAL)
    rtgs = allocate_cents([row['rtgs_advance'] for row in rows], RTGS_TOTAL)
    if sum(_money(row['repairs_maintenance']) for row in rows) != REPAIR_TOTAL:
        raise ValueError('Repair total differs from the reviewed workbook.')
    if sum(_money(row['revenue']) for row in rows) != REVENUE_TOTAL:
        raise ValueError('Revenue total differs from the reviewed workbook.')
    if len([row for row in rows if row['repairs_maintenance']]) != 23:
        raise ValueError('Expected 23 trip-linked repair expenses.')

    trips, expenses = [], []
    for index, (row, diesel_amount, rtgs_amount) in enumerate(zip(rows, diesel, rtgs), 1):
        date = row['date']
        vehicle = canonical_vehicle_number(row['vehicle_number'])
        capacity = canonical_vehicle_capacity(row['vehicle_capacity'])
        origin = canonical_location(row['from_location'])
        destination = canonical_location(row['to_location'])
        invoice = row['invoice_number']
        revenue = _money(row['revenue'])
        cash = _money(row['cash_advance'])
        upi = _money(row['upi'])
        toll = _money(row['toll_expense'])
        billtee = _money(row['billtee'])
        repair = _money(row['repairs_maintenance'])
        advance = rtgs_amount + cash + upi + diesel_amount + billtee
        cost = advance + toll
        balance = revenue - cost
        beneficiary = row['beneficiary_name'].strip()
        transporter = row['transporter_name'].strip()
        remark = f'{vehicle} {origin} to {destination}'
        common = {
            'batch_id': MARKER, 'trip_date': date, 'vehicle_number': vehicle,
            'vehicle_type': capacity, 'ownership_type': 'Own', 'branch': 'Andheri',
            'created_by': 'Vijay', 'status': 'Verified', 'rtgs_done': True,
            'rtgs_later': False, 'is_archived': False,
        }
        dtr = {
            'Branch': 'Andheri', 'Compnay Name': row['company_name'], 'Date': date.isoformat(),
            'Driver Name': row['driver_name'], 'Vehicle No.': vehicle, 'Vehicle Type': capacity,
            'Own/Outside Veh.': 'Own', 'From': origin, 'To': destination,
            'LR No.': invoice, 'Invoice No.': invoice,
            'Revenue': float(revenue), 'Transporter Freight': 0,
            'RTGS ADVANCE': float(rtgs_amount), 'Cash Adv.': float(cash),
            'UPI': float(upi), 'Diesel Adv.': float(diesel_amount),
            'Billtee': float(billtee), 'Total Adv.': float(advance),
            'Balance Amt.': float(balance), 'Toll Expense': float(toll),
            'Repairs & Maintenance': 0, 'Repair Reason': '',
            'Benificiary Name': beneficiary, 'Transporter Name': transporter,
            'Veh Placed by': 'Vijay', 'Remark': remark,
            'Diesel Qty': row['diesel_quantity'], 'Diesel Rate': row['diesel_rate'],
            '_vijay_october_replacement': True, '_source_row': index + 1,
        }
        trips.append({**common, 'report_scope': 'DTR',
            'company_name': row['company_name'], 'from_location': origin, 'to_location': destination,
            'invoice_number': invoice, 'beneficiary_name': beneficiary, 'transporter_name': transporter,
            'revenue': revenue, 'transporter_freight': 0, 'rtgs_advance': rtgs_amount,
            'cash_advance': cash, 'upi': upi, 'diesel_advance': diesel_amount,
            'diesel_quantity': row['diesel_quantity'] or None, 'amount': cost,
            'total_advance': advance, 'balance_amount': balance,
            'payment': 0, 'notes': remark,
            'payment_mode': ', '.join(name for name, value in (
                ('RTGS', rtgs_amount), ('Cash', cash), ('UPI', upi), ('Diesel', diesel_amount),
                ('Toll Expense', toll), ('Billtee', billtee)) if value),
            'dtr_data': dtr,
            'rtgs_data': {'BNF_NAME': beneficiary, 'BENE_ACC_NO': row['beneficiary_account_number'],
                          'BENE_IFSC': row['beneficiary_ifsc_code'], 'AMOUNT': float(rtgs_amount),
                          'REMARK': remark, 'Origin Area': 'Andheri'},
        })
        if repair:
            categories = {name: 0 for name in REPORT_EXPENSE_COLUMNS}
            categories[REPAIR_CATEGORY] = float(repair)
            expenses.append({**common, 'report_scope': 'Expense',
                'company_name': row['company_name'], 'invoice_number': '',
                'beneficiary_name': '', 'transporter_name': '',
                'expense_type': REPAIR_CATEGORY, 'amount': repair, 'revenue': 0,
                'payment_mode': 'Paid', 'notes': f'Repair and maintenance for trip {invoice}',
                'dtr_data': {'categories': categories, 'payments': {}, 'periods': {},
                             'Invoice No.': '', 'Driver Name': row['driver_name'],
                             '_source_trip_invoice': invoice,
                             '_vijay_october_replacement': True, '_source_row': index + 1},
                'rtgs_data': {},
            })
    assert sum(Decimal(str(row['diesel_advance'])) for row in trips) == DIESEL_TOTAL
    assert sum(Decimal(str(row['rtgs_advance'])) for row in trips) == RTGS_TOTAL
    return trips, expenses
