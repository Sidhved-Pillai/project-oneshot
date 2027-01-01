"""Invoice extraction and atomic publishing for Vijay's New Entry."""
from hashlib import sha256
import re

from sqlalchemy import select

from .case_jar import case_jar_totals, is_bisleri_invoice
from .dtr_dates import parse_dtr_date
from .invoice_numbers import invoice_identifier_tokens
from .request_store import requests
from .vehicle_normalization import canonical_vehicle_number
from .vijay_freight import master_customer, normalize_origin, revenue_freight
from .vijay_locations import short_invoice_location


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


SCAN_INSTRUCTIONS = (
    'Read one Bisleri invoice or TON delivery challan per file. '
    'Copy the labelled Invoice No exactly and never pad or truncate it. If you see distinct invoices return each separately. '
    'Read handwritten and printed vehicle registration in the transport section. '
    'Read the Shipped From depot and Shipped To locality into from_location and to_location. '
    'Return exactly one short locality per field, without streets, buildings, postcodes, state or company names. '
    'Return the full physical delivery address separately in delivery_address for master matching. '
    'Read the delivery customer code and the business name only from Shipped To. '
    'On both TON challans and MUM invoices, transcribe every product description and its printed Qty in items. '
    'Never use Free Qty, pack sizes, rates, taxes, or total rows. Never classify or calculate Case and Jar. '
    'Keep separate product lines separate. Do not use the invoice total for freight.'
)


def route_fields(row):
    master = master_customer(row.delivery_customer_code)
    origin = short_invoice_location(normalize_origin(row.from_location), origin=True)
    destination = next((place for value in (master[1] if master else '', row.to_location, row.delivery_address)
                        if (place := short_invoice_location(value))), '')
    return origin, destination, master[0] if master else row.customer_name


def product_quantities(items):
    """Keep unknown or incomplete product tables distinct from a confirmed zero."""
    products = [item for item in items if not re.fullmatch(
        r'(?:grand\s+|sub\s*)?total(?:\s+qty)?', item.description.strip(), re.IGNORECASE)]
    if not products or any(case_jar_totals([item]) == (None, None) for item in products):
        return None, None
    return case_jar_totals(products)


class InvoiceScanReview(ValueError):
    pass


def scan_invoice(file, extract, api_key, model, customers, *, reread=True):
    result, _ = extract(
        api_key, 'ENTRY',
        SCAN_INSTRUCTIONS,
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
    origin, destination, customer = route_fields(row)
    date = parse_dtr_date(row.date)
    cases, jars = product_quantities(row.items)
    missing = [name for name, value in (
        ('from_location', origin), ('to_location', destination), ('customer_name', customer),
        ('vehicle_number', row.vehicle_number), ('date', date),
    ) if not value]
    if cases is None:
        missing.append('items')
    if not invoice or invoice_number_issue(invoice):
        missing.append('invoice_number')
    if missing and reread:
        try:
            recovered, _ = extract(
                api_key, 'ENTRY', SCAN_INSTRUCTIONS +
                ' Reinspect these missing or uncertain fields on the same original: ' + ', '.join(missing) +
                '. Inspect text intersecting stamps and handwritten transport details. Never invent missing information.',
                [file], model, high_detail=True,
            )
        except Exception:
            recovered = None
        if recovered and len(recovered.rows) == 1:
            second = recovered.rows[0]
            alternative = (second.invoice_number or next(iter(second.invoice_numbers), '')).strip().upper()
            if not alternative or alternative == invoice or 'invoice_number' in missing:
                retry_origin, retry_destination, retry_customer = route_fields(second)
                origin, destination, customer = (origin or retry_origin, destination or retry_destination,
                                                 customer or retry_customer)
                date = date or parse_dtr_date(second.date)
                for field in ('vehicle_number', 'vehicle_capacity', 'branch', 'ownership_type', 'delivery_customer_code'):
                    if not getattr(row, field):
                        setattr(row, field, getattr(second, field))
                if alternative[:3] in SERIES_LENGTHS and not invoice_number_issue(alternative) and 'invoice_number' in missing:
                    invoice = alternative
                if 'items' in missing:
                    cases, jars = product_quantities(second.items)
    plate = canonical_vehicle_number(row.vehicle_number)
    if plate:
        history = [trip for _, trip in customers if canonical_vehicle_number(trip.get('vehicle_number')) == plate
                   and date and (trip_date := parse_dtr_date(trip.get('trip_date'))) and trip_date <= date]
        for field, column in (('branch', 'branch'), ('ownership_type', 'ownership_type')):
            options = {trip[column] for trip in history if trip.get(column)}
            if not getattr(row, field) and len(options) == 1:
                setattr(row, field, next(iter(options)))
    freight_invoice = '' if invoice_number_issue(invoice) else invoice
    freight = revenue_freight(customer, origin, destination, date, freight_invoice, customers,
                              row.delivery_customer_code)
    return dict(zip(FIELDS, (date.isoformat() if date else '', invoice,
                             plate, origin, destination, customer,
                             row.vehicle_capacity or "9 MT", cases, jars, freight, row.branch, row.ownership_type)))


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


def save_invoice_batch(store, owner, batch_id, records, *, draft_version=None):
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
        if draft_version is not None:
            from .vijay_invoice_draft import clear_invoice_draft

            clear_invoice_draft(conn, draft_version)
        store._create_workbook_records(conn, [{**record, 'batch_id': batch_id} for record in records])
