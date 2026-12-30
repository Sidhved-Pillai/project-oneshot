"""Parse Vijay's Records workbook and prepare reviewed rows for the record store."""
import datetime as dt
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

import openpyxl
import xlrd

from .pnl_report import REPORT_EXPENSE_COLUMNS

MAX_UPLOAD_MB = 200
NUMBERS = (
    'Revenue Freight', 'Transporter Freight', 'RTGS', 'Cash', 'UPI', 'Diesel',
    'Diesel Qty', 'Diesel Rate', 'Toll Expense', 'Repairs & Maintenance',
    'Billtee', 'Unloading Expense', 'Payment', 'Card', 'Amount', *REPORT_EXPENSE_COLUMNS,
)
FIELDS = (
    'Sr. No.', 'Record Type', 'Branch', 'Company Name', 'Date', 'Driver Name', 'Vehicle Number',
    'Vehicle Capacity', 'Own / Outside', 'From', 'To', 'Invoice Number', 'Revenue Freight',
    'LR Number', 'Beneficiary Name', 'Account Number', 'IFSC Code', 'Transporter Name',
    'Vehicle Placed By', 'Customer Name', 'Diesel Pump Name', 'Card Name', 'Cardholders Name',
    'Remarks', 'Repair Reason', 'Case', 'Jar', 'Expense Heading',
    'Document ID', 'Insurance Period Start', 'Insurance Period End', 'Vehicle Tax Period Start',
    'Vehicle Tax Period End', *(name for name in NUMBERS if name != 'Revenue Freight'),
)


def header_key(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


HEADERS = {header_key(field): field for field in FIELDS}
HEADERS.update({
    'type': 'Own / Outside', 'capacity': 'Vehicle Capacity', 'vehicleno': 'Vehicle Number',
    'invoiceno': 'Invoice Number', 'lrno': 'LR Number', 'revenue': 'Revenue Freight',
    'dieselamount': 'Diesel', 'deiselamount': 'Diesel', 'diesalamount': 'Diesel',
    'toll': 'Toll Expense', 'revenuefrieght': 'Revenue Freight',
    'vehicalno': 'Vehicle Number', 'vehicelno': 'Vehicle Number',
    'killbilldocumentid': 'Document ID', 'freightcharge': 'Revenue Freight', 'vehicletype': 'Vehicle Capacity',
    'unloadingcharges': 'Unloading Expense', 'unloadingexpence': 'Unloading Expense',
    'repairmaintenance': 'Repairs & Maintenance', 'repairmaintaence': 'Repairs & Maintenance', 'repairsmaintence': 'Repairs & Maintenance', 'repairsmaintenence': 'Repairs & Maintenance',
})
# The workbook has different columns for trip repairs and direct-expense repairs.
HEADERS['repairsmaintenance'] = 'Repairs & Maintenance'
HEADERS['repairandmaintenance'] = 'Repair and maintenance'


TRIP_UPLOAD_COLUMNS = {
    'Sr. No.': 'Sr. No.', 'Date': 'Date', 'Invoice Number': 'Invoice No.',
    'Vehicle Number': 'Vehicle No.', 'From': 'From', 'Customer Name': 'Customer Name',
    'To': 'To', 'Vehicle Capacity': 'Vehicle Capacity', 'Case': 'Case', 'Jar': 'Jar',
    'Revenue Freight': 'Revenue Freight', 'Diesel': 'Diesel Amount', 'RTGS': 'RTGS',
    'Toll Expense': 'Toll', 'Unloading Expense': 'Unloading Expense',
    'Repairs & Maintenance': 'Repairs & Maintenance',
}


def cell_text(value, format_code=''):
    if value is None:
        return ''
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value == int(value):
        if re.fullmatch(r'0+', format_code):
            return str(int(value)).zfill(len(format_code))
        return str(int(value))
    return str(value).strip()


def _xlsx_sheets(content):
    workbook = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in workbook:
            yield sheet.title, (
                [cell_text(cell.value, cell.number_format or '') for cell in row]
                for row in sheet.iter_rows()
            )
    finally:
        workbook.close()


def _xls_sheets(content):
    workbook = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True)

    def rows(sheet):
        for index in range(sheet.nrows):
            values = []
            for cell in sheet.row(index):
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(value, workbook.datemode)
                code = workbook.xf_list[cell.xf_index].format_key
                fmt = workbook.format_map.get(code)
                values.append(cell_text(value, fmt.format_str if fmt else ''))
            yield values

    try:
        for sheet in workbook.sheets():
            yield sheet.name, rows(sheet)
    finally:
        workbook.release_resources()


def read_workbook(filename, content):
    if len(content) > MAX_UPLOAD_MB * 1024**2:
        raise ValueError('Choose a workbook up to 200 MB.')
    suffix = filename.rsplit('.', 1)[-1].casefold()
    if suffix not in {'xls', 'xlsx'}:
        raise ValueError('Choose an XLS or XLSX workbook.')
    sheets = _xlsx_sheets(content) if suffix == 'xlsx' else _xls_sheets(content)
    output = []
    for title, rows in sheets:
        mapping = {}
        for index, cells in enumerate(rows, 1):
            if not mapping:
                candidate = {i: HEADERS[header_key(value)] for i, value in enumerate(cells) if header_key(value) in HEADERS}
                if 'Date' in candidate.values() and len(candidate) >= 2:
                    mapping = candidate
                    trip_upload = 'Company Name' not in mapping.values() and {
                        'Invoice Number', 'Vehicle Number', 'From', 'To', 'Customer Name',
                    }.issubset(mapping.values())
                continue
            row = {field: cells[i] for i, field in mapping.items() if i < len(cells) and cells[i]}
            if not row.keys() - {'Sr. No.'}:
                continue
            if trip_upload:
                row.update({'Record Type': 'Trip', 'Branch': 'Andheri', 'Company Name': 'Bisleri International Private Limited'})
            elif not row.get('Record Type'):
                has_expense = row.get('Expense Heading') or any(
                    row.get(name, '') not in ('', '0', '0.00') for name in REPORT_EXPENSE_COLUMNS
                )
                row['Record Type'] = 'Direct Expense' if has_expense or 'expense' in title.casefold() else 'Trip'
            output.append({'source': f'{title}, row {index}', 'cells': row, 'trip_upload': trip_upload})
    if not output:
        raise ValueError('No entries found. Include a Date column and the Records workbook headers.')
    return output


def amount(value):
    text = str(value or '').replace('₹', '').replace(',', '').strip()
    if text in {'', '-', '–', '—'}:
        return 0.0
    try:
        parsed = Decimal(text)
        if not parsed.is_finite() or abs(parsed) >= 10**12:
            raise InvalidOperation
        return float(parsed)
    except InvalidOperation:
        raise ValueError('Enter a valid amount.') from None


def date_value(value):
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d-%b-%y', '%d-%b-%Y'):
        try:
            return dt.datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise ValueError('Enter a date as DD/MM/YYYY or YYYY-MM-DD.')


def prepare_row(row):
    cells = row['cells']
    values = {}
    for field in NUMBERS:
        try:
            values[field] = amount(cells.get(field))
        except ValueError as exc:
            raise ValueError(f'{field}. {exc}') from None
    date = date_value(cells.get('Date', ''))
    if row.get('trip_upload'):
        for field in ('Case', 'Jar'):
            try:
                values[field] = amount(cells.get(field))
            except ValueError as exc:
                raise ValueError(f'{field}. {exc}') from None
    if date.year < 2026:
        raise ValueError('Choose a date in 2026 or later.')
    kind = header_key(cells.get('Record Type'))
    if kind not in {'trip', 'expense', 'directexpense'}:
        raise ValueError('Choose Trip or Direct Expense as the record type.')
    is_expense = kind != 'trip'
    categories = {name: values[name] for name in REPORT_EXPENSE_COLUMNS}
    heading = cells.get('Expense Heading', '')
    if is_expense and heading:
        category = next((name for name in categories if header_key(name) == header_key(heading)), None)
        if not category:
            raise ValueError(f'Unknown expense heading {heading!r}.')
        categories[category] = categories[category] or values['Amount']
    if is_expense and not any(categories.values()):
        raise ValueError('Enter an amount in at least one direct-expense category.')
    if not is_expense:
        if not row.get('trip_upload') and not all(cells.get(field) for field in ('Branch', 'Company Name', 'Vehicle Number', 'From', 'To')):
            raise ValueError('Branch, Company Name, Vehicle Number, From and To are required.')
        if not row.get('trip_upload') and cells.get('Company Name') != 'Empty Vehicle' and not cells.get('Invoice Number'):
            raise ValueError('Invoice Number is required.')
        if any(categories.values()):
            raise ValueError('Move direct-expense amounts to a Direct Expense row.')
    periods = {}
    for name in ('Insurance', 'Vehicle Tax'):
        start, end = (cells.get(f'{name} Period {edge}', '') for edge in ('Start', 'End'))
        if is_expense and categories[name] and (start or end):
            periods[name] = (date_value(start), date_value(end))
            if periods[name][0] > periods[name][1]:
                raise ValueError(f'{name} period end must follow its start.')
    ownership = cells.get('Own / Outside', '') or 'Own'
    if ownership.casefold() not in {'own', 'outside'}:
        raise ValueError('Choose Own or Outside for vehicle ownership.')
    return {
        **categories, 'date': date, 'branch': cells.get('Branch') or 'Andheri',
        'company_name': cells.get('Company Name', ''), 'custom_company_name': False,
        'vehicle_number': cells.get('Vehicle Number', ''), 'vehicle_capacity': cells.get('Vehicle Capacity', ''),
        'ownership_type': ownership.title(), 'from_location': cells.get('From', ''), 'to_location': cells.get('To', ''),
        'invoice_number': cells.get('Invoice Number', ''), 'lr_number': cells.get('LR Number', ''),
        'driver_name': cells.get('Driver Name', ''), 'customer_name': cells.get('Customer Name', ''),
        'beneficiary_name': cells.get('Beneficiary Name', ''), 'beneficiary_account_number': cells.get('Account Number', ''),
        'beneficiary_ifsc_code': cells.get('IFSC Code', ''), 'transporter_name': cells.get('Transporter Name', ''),
        'vehicle_placed_by': cells.get('Vehicle Placed By', '') or 'Vijay',
        'revenue': values['Revenue Freight'], 'transporter_freight': values['Transporter Freight'],
        'rtgs_advance': values['RTGS'], 'cash_advance': values['Cash'], 'upi': values['UPI'],
        'diesel_advance': values['Diesel'], 'diesel_quantity': values['Diesel Qty'], 'diesel_rate': values['Diesel Rate'],
        'toll_expense': values['Toll Expense'], 'repairs_maintenance': values['Repairs & Maintenance'],
        'billtee': values['Billtee'], 'card': values['Card'], 'payment': values['Payment'],
        'unloading_expense': values['Unloading Expense'], 'trip_upload': bool(row.get('trip_upload')),
        'repair_reason': cells.get('Repair Reason', ''), 'diesel_pump_name': cells.get('Diesel Pump Name', ''),
        'card_name': cells.get('Card Name', ''), 'cardholders_name': cells.get('Cardholders Name', ''),
        'document_id': cells.get('Document ID', ''),
        'remarks': cells.get('Remarks', ''), 'cases': values.get('Case', cells.get('Case', '')), 'jars': values.get('Jar', cells.get('Jar', '')),
        **{f'{name}_period': value for name, value in periods.items()}, 'is_expense': is_expense,
    }


def prepare_upload_records(row):
    values = prepare_row(row)
    repair = values['repairs_maintenance']
    if not row.get('trip_upload') or not repair:
        return [values]
    return [
        {**values, 'repairs_maintenance': 0},
        {
            **values, 'is_expense': True, 'Repair and maintenance': repair,
            'revenue': 0, 'rtgs_advance': 0, 'diesel_advance': 0, 'diesel_quantity': 0,
            'diesel_rate': 0, 'cash_advance': 0, 'upi': 0, 'card': 0, 'payment': 0,
            'remarks': f"Repair and maintenance for trip {values['invoice_number']}",
        },
    ]


def check_duplicate_trips(records, existing):
    """Reject repeated invoices and LR identifiers before publishing any rows."""
    import json

    from .invoice_numbers import invoice_identifier_tokens

    seen = set()
    for row in existing:
        data = row.get('dtr_data') or '{}'
        if isinstance(data, str):
            data = json.loads(data)
        seen.update(invoice_identifier_tokens(row.get('invoice_number')))
        seen.update(invoice_identifier_tokens(data.get('LR No.')))
    for row in records:
        if row['report_scope'] == 'Expense' or row.get('company_name') == 'Empty Vehicle':
            continue
        identifiers = set(invoice_identifier_tokens(row.get('invoice_number')))
        identifiers.update(invoice_identifier_tokens(row['dtr_data'].get('LR No.')))
        if identifiers & seen:
            raise ValueError(f"Invoice or LR {row['invoice_number']} is already present in Records or in this workbook.")
        seen.update(identifiers)
