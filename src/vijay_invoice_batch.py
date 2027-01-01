"""Invoice extraction and atomic publishing for Vijay's New Entry."""
from hashlib import sha256

from sqlalchemy import select

from .case_jar import case_jar_totals, is_bisleri_invoice
from .dtr_dates import parse_dtr_date
from .invoice_numbers import invoice_identifier_tokens
from .request_store import requests
from .vehicle_normalization import canonical_vehicle_number
from .vijay_freight import master_customer, normalize_origin, revenue_freight
from .vijay_locations import canonical_vijay_location


FIELDS = ('Date', 'Invoice Number', 'Vehicle Number', 'From', 'To', 'Customer Name',
          'Vehicle Capacity', 'Case', 'Jar', 'Revenue Freight', 'Branch', 'Own / Outside')

DOCUMENT_ID = '_vijay_invoice_document_id'
SERIES_LENGTHS = {'TON': 12, 'MUM': 15}


def invoice_number_issue(value):
    value = str(value or '').strip()
    prefix = value[:3].upper()
    expected = SERIES_LENGTHS.get(prefix)
    if expected and (len(value) != expected or any(char.isspace() for char in value)):
        return f'{prefix} invoice numbers must be exactly {expected} characters, including the prefix, with no spaces.'
    return None


def source_document_id(data):
    """Give the same original bytes the same reference, independent of filename."""
    return 'INV-' + sha256(data).hexdigest()


class InvoiceScanReview(ValueError):
    pass


def scan_invoice(file, extract, api_key, model, customers):
    result, _ = extract(
        api_key, 'ENTRY',
        'Read one Bisleri invoice per file, including the delivery customer code, '
        'dispatch depot, delivery destination, vehicle capacity, and product quantities. '
        'If the file contains distinct invoices, return each in a separate row. '
        'Copy the invoice number exactly. TON has 12 characters and MUM has 15. '
        'Never add or remove characters to reach these lengths. Never use the invoice total for freight.',
        [file], model, high_detail=True,
    )
    if not result.rows:
        raise InvoiceScanReview('No Bisleri invoice was identified. Check the source before entering details.')
    if len(result.rows) != 1:
        raise InvoiceScanReview('This file contains multiple invoice readings. Upload each invoice as a separate file.')
    row = result.rows[0]
    invoices = list(dict.fromkeys(str(value).strip().upper()
                                  for value in [row.invoice_number, *row.invoice_numbers] if str(value or '').strip()))
    if len(invoices) > 1:
        raise InvoiceScanReview('This file contains multiple invoice readings. Check the source before entering details.')
    invoice = invoices[0] if invoices else ''
    if invoice[:3] not in SERIES_LENGTHS:
        if not is_bisleri_invoice(row):
            raise InvoiceScanReview('No Bisleri invoice was identified. Check the source before entering details.')
        invoice = ''
    master = master_customer(row.delivery_customer_code)
    customer = master[0] if master else row.customer_name
    destination = master[1] if master else canonical_vijay_location(row.delivery_address or row.to_location)
    origin = normalize_origin(row.from_location)
    date = parse_dtr_date(row.date)
    cases, jars = case_jar_totals(row.items)
    freight_invoice = '' if invoice_number_issue(invoice) else invoice
    freight = revenue_freight(customer, origin, destination, date, freight_invoice, customers,
                              row.delivery_customer_code)
    return dict(zip(FIELDS, (date.isoformat() if date else '', invoice,
                             canonical_vehicle_number(row.vehicle_number), origin, destination, customer,
                             row.vehicle_capacity, cases, jars, freight, row.branch, row.ownership_type)))


def invoice_conflicts(rows, existing):
    """Flag matches against active Records and other included rows."""
    seen = set()
    for row in existing:
        seen.update(invoice_identifier_tokens(row.get('invoice_number')))
        seen.update(invoice_identifier_tokens(row.get('LR No.')))
    conflicts = set()
    for index, invoice in enumerate(rows):
        keys = set(invoice_identifier_tokens(invoice))
        if seen.intersection(keys):
            conflicts.add(index)
        else:
            seen.update(keys)
    return conflicts


def save_invoice_batch(store, owner, batch_id, records):
    if owner != 'Vijay' or not records or any(
        row.get('created_by') != owner or row.get('report_scope') != 'DTR' or not row.get('source_image')
        for row in records
    ):
        raise ValueError('Only Vijay’s reviewed invoice trips can be saved here.')
    for row in records:
        if issue := invoice_number_issue(row.get('invoice_number')):
            raise ValueError(issue)
    records = [{**row, 'dtr_data': {**row['dtr_data'],
                                   DOCUMENT_ID: source_document_id(row['source_image'])}} for row in records]
    with store.engine.begin() as conn:
        store._lock_entry_review(conn)
        existing_batch = conn.execute(select(requests.c.id).where(
            requests.c.created_by == owner, requests.c.batch_id == batch_id,
        ).limit(1)).first()
        if existing_batch is not None:
            return
        existing = conn.execute(select(requests.c.invoice_number, requests.c.dtr_data).where(
            requests.c.created_by == owner, requests.c.report_scope != 'Expense',
            requests.c.is_archived.is_(False), requests.c.status != 'Cancelled',
        )).mappings()
        from .vijay_workbook import check_duplicate_trips

        check_duplicate_trips(records, existing)
        store._create_workbook_records(conn, [{**record, 'batch_id': batch_id} for record in records])
