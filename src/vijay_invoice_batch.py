"""Invoice extraction and atomic publishing for Vijay's New Entry."""
from sqlalchemy import select

from .case_jar import case_jar_totals, is_bisleri_invoice
from .dtr_dates import parse_dtr_date
from .invoice_numbers import invoice_identifier_tokens, vijay_invoice_numbers
from .request_store import requests
from .vehicle_normalization import canonical_vehicle_number
from .vijay_freight import master_customer, normalize_origin, revenue_freight
from .vijay_locations import canonical_vijay_location


FIELDS = ('Date', 'Invoice Number', 'Vehicle Number', 'From', 'To', 'Customer Name',
          'Vehicle Capacity', 'Case', 'Jar', 'Revenue Freight', 'Branch', 'Own / Outside')


class InvoiceScanReview(ValueError):
    pass


def scan_invoice(file, extract, api_key, model, customers):
    result, _ = extract(
        api_key, 'ENTRY',
        'Read one Bisleri invoice per file, including the delivery customer code, '
        'dispatch depot, delivery destination, vehicle capacity, and product quantities. '
        'If the file contains distinct invoices, return each in a separate row. '
        'Never use the invoice total for freight.',
        [file], model, high_detail=True,
    )
    if not result.rows or not any(is_bisleri_invoice(row) for row in result.rows):
        raise InvoiceScanReview('No Bisleri invoice was identified. Check the source before entering details.')
    if len(result.rows) != 1:
        raise InvoiceScanReview('This file contains multiple invoice readings. Upload each invoice as a separate file.')
    row = result.rows[0]
    invoices = vijay_invoice_numbers([row.invoice_number, *row.invoice_numbers])
    if len(invoices) > 1:
        raise InvoiceScanReview('This file contains multiple invoice numbers. Upload each invoice as a separate file.')
    invoice = invoices[0] if invoices else ''
    master = master_customer(row.delivery_customer_code)
    customer = master[0] if master else row.customer_name
    destination = master[1] if master else canonical_vijay_location(row.delivery_address or row.to_location)
    origin = normalize_origin(row.from_location)
    date = parse_dtr_date(row.date)
    cases, jars = case_jar_totals(row.items)
    freight = revenue_freight(customer, origin, destination, date, invoice, customers, row.delivery_customer_code)
    return dict(zip(FIELDS, (date.isoformat() if date else '', invoice,
                             canonical_vehicle_number(row.vehicle_number), origin, destination, customer,
                             row.vehicle_capacity, cases, jars, freight, row.branch, row.ownership_type)))


def invoice_conflicts(rows, existing):
    """Keep the first copy in the preview and identify rows already in Records."""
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
