"""Prepare Shyam's April–August 2026 primary DTR sheets for a reviewed import."""
import argparse
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path

from openpyxl import load_workbook

from src.company_catalog import COMPANIES
from src.text_normalization import (
    canonical_branch, canonical_company, canonical_location, canonical_ownership,
    canonical_vehicle_capacity,
)
from src.transporter_profiles import canonical_transporter_name
from src.trip_dtr_report import DTR_REVIEW_COLUMNS
from src.historical_dtr_batch import SHYAM_HISTORY_BATCH
from src.vehicle_normalization import canonical_vehicle_number
from src.vehicle_placer import canonical_vehicle_placer


COMPANY_ALIASES = {alias: COMPANIES[index] for alias, index in {
    'bipl': 0, 'gk': 1, 'hccbpl': 2, 'weber': 4, 'sonalco': 5,
    'vk patel': 7, 'empty': 8, 'myk-manish': 9, 'sg': 3,
}.items()}
AMOUNTS = {
    'Revenue': 'revenue', 'Transporter Freight': 'transporter_freight',
    'RTGS ADVANCE': 'rtgs_advance', 'Cash Adv.': 'cash_advance', 'UPI': 'upi',
    'Diesel Qty': 'diesel_quantity', 'Diesel Adv.': 'diesel_advance',
    'Total Adv.': 'total_advance', 'Balance Amt.': 'balance_amount', 'Payment': 'payment',
}


def clean(value):
    return ' '.join(str(value if value is not None else '').split())


def amount(value):
    if value in (None, '', '-'):
        return 0
    parsed = Decimal(str(value).replace(',', ''))
    if not parsed.is_finite():
        raise ValueError('Non-finite source amount')
    return float(parsed.quantize(Decimal('0.01')))


def normalize(row, workbook_name, sheet, line):
    day = row['Date']
    if not isinstance(day, (date, datetime)):
        raise ValueError('Missing or invalid trip date')
    if isinstance(day, datetime):
        day = day.date()
    if not date(2026, 4, 1) <= day < date(2026, 9, 1):
        raise ValueError('Trip date outside April–August 2026')
    original_company = clean(row['Compnay Name'])
    company = COMPANY_ALIASES.get(original_company.casefold()) or canonical_company(original_company, COMPANIES)
    transporter = canonical_transporter_name(row.get('Transporter Name'))
    data = {field: row.get(field) for field in DTR_REVIEW_COLUMNS if field != 'Sr No.'}
    values = {
        field: amount(row.get(heading))
        for heading, field in AMOUNTS.items()
    }
    for heading, field in AMOUNTS.items():
        data[heading] = values[field]
    data.update({
        'Date': day.isoformat(),
        'Compnay Name': company,
        'Branch': canonical_branch(row.get('Branch')),
        'Transporter Name': transporter,
        'Vehicle No.': canonical_vehicle_number(clean(row.get('Vehicle No.'))),
        'Vehicle Type': canonical_vehicle_capacity(row.get('Vehicle Type')),
        'Own/Outside Veh.': canonical_ownership(row.get('Own/Outside Veh.')),
        'From': canonical_location(row.get('From')),
        'To': canonical_location(row.get('To')),
        'Invoice No.': clean(row.get('Invoice No.')),
        'LR No.': clean(row.get('LR No.')),
        'Veh Placed by': canonical_vehicle_placer(row.get('Veh Placed by')),
        'Billtee': amount(row.get('Billtee')),
        'Unloading Charges': amount(row.get('Loading & Unloading')),
        '_historical_source': {'workbook': workbook_name, 'sheet': sheet, 'row': line},
        '_historical_company': original_company,
    })
    if not data['Vehicle No.'] or not data['Branch']:
        raise ValueError('Missing vehicle or branch')
    return {
        **values, 'trip_date': day.isoformat(), 'company_name': company,
        'branch': data['Branch'], 'transporter_name': transporter,
        'vehicle_number': data['Vehicle No.'], 'vehicle_type': data['Vehicle Type'],
        'ownership_type': data['Own/Outside Veh.'], 'from_location': data['From'],
        'to_location': data['To'], 'invoice_number': data['Invoice No.'],
        'beneficiary_name': clean(row.get('Benificiary Name')),
        'amount': values['total_advance'], 'notes': clean(row.get('Remark')),
        'source_filename': workbook_name, 'report_scope': 'DTR', 'status': 'Verified',
        'created_by': 'Shyam', 'batch_id': SHYAM_HISTORY_BATCH, 'dtr_data': data,
    }


def prepare(paths):
    prepared, exceptions = [], []
    seen = set()
    for path in sorted(paths):
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            rows = sheet.iter_rows(max_col=40, values_only=True)
            headers = [clean(value) for value in next(rows)]
            if not {'Date', 'Vehicle No.', 'Compnay Name', 'Revenue'} <= set(headers):
                raise ValueError(f'{path.name}: unrecognized DTR header')
            for line, cells in enumerate(rows, start=2):
                row = dict(zip(headers, cells))
                if not clean(row.get('Vehicle No.')):
                    continue
                if (path.name == 'DTR - JUNE 26-27.xlsx' and line == 283
                        and clean(row.get('Invoice No.')) == 'TON270098507'
                        and clean(row.get('Remark')).casefold() == 'trip date & vehicle check pending'):
                    exceptions.append([path.name, sheet.title, line, 'Duplicate of June DTR row 274'])
                    continue
                try:
                    record = normalize(row, path.name, sheet.title, line)
                except (InvalidOperation, ValueError) as exc:
                    exceptions.append([path.name, sheet.title, line, str(exc)])
                    continue
                fingerprint = json.dumps({
                    key: value for key, value in record['dtr_data'].items() if not key.startswith('_')
                }, sort_keys=True, default=str)
                if fingerprint in seen:
                    exceptions.append([path.name, sheet.title, line, 'Repeated DTR row'])
                    continue
                seen.add(fingerprint)
                prepared.append(record)
        finally:
            workbook.close()
    return prepared, exceptions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbooks', nargs='+', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    rows, exceptions = prepare(args.workbooks)
    args.output.write_text(json.dumps({'rows': rows, 'exceptions': exceptions}, default=str))
    print('Prepared by month:', dict(sorted(Counter(row['trip_date'][:7] for row in rows).items())))
    print('Exceptions:', len(exceptions))
    print('Company review:', dict(Counter(row['company_name'] for row in rows if row['company_name'] not in COMPANIES)))


if __name__ == '__main__':
    main()
