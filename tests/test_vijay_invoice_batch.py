from datetime import date

import pytest

from src.ai_intake import UnifiedIntakeResult
from src.request_store import RequestStore
from src.vijay_invoice_batch import invoice_conflicts, save_invoice_batch, scan_invoice


FILE = {'filename': 'test.pdf', 'mime_type': 'application/pdf', 'data': b'%PDF-test'}


@pytest.mark.parametrize('invoice', ['MUMCIN270098706', 'TON12345'])
def test_scan_preserves_invoice_reading_and_classifies_quantities(invoice):
    def extract(key, mode, instructions, files, model, high_detail):
        assert mode == 'ENTRY' and files == [FILE] and high_detail
        return UnifiedIntakeResult(rows=[{
            'company_name': 'Bisleri', 'date': '2026-12-24', 'invoice_number': invoice,
            'vehicle_number': 'mh 48 ag 8552', 'from_location': 'Vasai', 'to_location': 'Test destination',
            'customer_name': 'Test customer', 'revenue': 99999,
            'items': [{'description': '20 L jar', 'quantity': 5}, {'description': 'Water 1L', 'quantity': 12}],
        }]), None

    cells = scan_invoice(FILE, extract, 'test-only', None, [])
    assert cells['Date'] == '2026-12-24'
    assert cells['Invoice Number'] == invoice
    assert cells['Vehicle Number'] == 'MH48AG8552'
    assert (cells['Case'], cells['Jar']) == (12, 5)
    assert cells['Revenue Freight'] is None


def test_invoice_batch_is_atomic_and_retryable_with_attached_evidence(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'invoice-test.db'}")

    def payload(invoice):
        return {'created_by': 'Vijay', 'report_scope': 'DTR', 'trip_date': date(2026, 12, 24),
                'vehicle_number': 'MH48AG8552', 'invoice_number': invoice, 'status': 'Verified', 'dtr_data': {'LR No.': invoice},
                'source_image': FILE['data'], 'source_filename': FILE['filename'],
                'source_mime_type': FILE['mime_type']}

    save_invoice_batch(store, 'Vijay', 'batch-1', [payload('INV001'), payload('INV002')])
    save_invoice_batch(store, 'Vijay', 'batch-1', [payload('INV001'), payload('INV002')])
    with pytest.raises(ValueError, match='exactly 12 characters'):
        save_invoice_batch(store, 'Vijay', 'invalid-batch', [payload('INV003'), payload('TON123')])
    with pytest.raises(ValueError, match='already present'):
        save_invoice_batch(store, 'Vijay', 'batch-2', [payload('INV003'), payload('inv001')])
    rows, *_ = store.dashboard_snapshot(include_payments=False, include_logs=False)
    assert {row['invoice_number'] for row in rows} == {'INV001', 'INV002'}
    assert all(store.get_evidence(row['request_number'])['source_image'] == FILE['data'] for row in rows)
    assert invoice_conflicts(['inv-001', 'INV003', 'inv003'], rows) == {0, 2}


@pytest.mark.parametrize(('invoice', 'expected_length'), [
    ('TON12345678', 12), ('TON1234567890', 12), ('MUMCIN27009870', 15),
    ('MUMCIN2700987069', 15), ('TON1234 6789', 12),
    ('TON123456789', None), ('MUMCIN270098706', None),
])
def test_known_invoice_series_lengths(invoice, expected_length):
    from src.vijay_invoice_batch import invoice_number_issue

    issue = invoice_number_issue(invoice)
    if expected_length:
        assert f'exactly {expected_length} characters' in issue
    else:
        assert issue is None


def test_duplicate_preview_can_be_corrected_and_document_id_survives(tmp_path, monkeypatch):
    import json

    from streamlit.testing.v1 import AppTest

    from src.vijay_invoice_batch import DOCUMENT_ID, source_document_id

    url = f"sqlite:///{tmp_path / 'duplicate-preview.db'}"
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    store = RequestStore(url)
    original = 'MUMCIN270098706'
    corrected = 'MUMCIN270098707'
    store.create({'created_by': 'Vijay', 'report_scope': 'DTR', 'trip_date': date(2026, 12, 24),
                  'vehicle_number': 'MH48AG8552', 'invoice_number': original, 'status': 'Verified'})
    app = AppTest.from_file('app.py', default_timeout=30)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Vijay'
    app.session_state['vijay_invoice_batch'] = {
        'id': 'test-duplicate-preview', 'files': [FILE], 'duplicate_names': [],
        'items': [{'file': FILE, 'cells': {'Date': '2026-12-24', 'Invoice Number': original,
                    'Vehicle Number': 'MH48AG8552', 'From': 'Vasai', 'To': 'Pune', 'Customer Name': 'Test consignee',
                    'Revenue Freight': 4644, 'Case': 120, 'Jar': 0, 'Branch': 'Pune', 'Own / Outside': 'Own'}}],
    }
    event = {}
    rendered = {}

    def review_table(**kwargs):
        rendered.update(kwargs)
        return event or None

    monkeypatch.setattr('src.vijay_invoice_entry._review_table', review_table)
    app.run()
    new_entry = app.tabs[0]
    assert rendered['rows'][0]['status'] == 'Possible duplicate'
    assert next(b for b in new_entry.button if b.label == 'Save to Records').disabled
    reference = source_document_id(FILE['data'])
    assert rendered['rows'][0]['document'] == reference
    event.update(action='edit', index=0, nonce='open-test-trip')
    app.run()
    assert any(field.label == 'Invoice Number' for field in app.text_input)
    from src.vijay_invoice_entry import validated_cells

    cells = app.session_state['vijay_invoice_batch']['items'][0]['cells']
    with pytest.raises(ValueError, match='exactly 12 characters'):
        validated_cells({**cells, 'Invoice Number': 'TON123'})
    cells['Invoice Number'] = corrected
    app.run()
    assert not app.exception
    next(b for b in app.tabs[0].button if b.label == 'Save to Records').click().run()
    assert not app.error
    saved, *_ = store.dashboard_snapshot(include_payments=False, include_logs=False)
    original_trip, = [row for row in saved if row['invoice_number'] == original]
    corrected_trip, = [row for row in saved if row['invoice_number'] == corrected]
    assert DOCUMENT_ID not in json.loads(original_trip['dtr_data'])
    assert json.loads(corrected_trip['dtr_data'])[DOCUMENT_ID] == reference
    assert store.get_evidence(corrected_trip['request_number'])['source_image'] == FILE['data']


def test_retry_recovers_printed_quantities_and_short_route():
    base = {
        'company_name': 'Bisleri', 'invoice_number': 'MUMCIN270098706',
        'date': '2026-12-24', 'from_location': 'Thane Depot',
        'to_location': 'Shop No 9, Unknown Warehouse Building, Maharashtra 400001',
        'customer_name': 'Test consignee',
    }
    prompts = []

    def extract(key, mode, instructions, files, model, high_detail):
        prompts.append(instructions)
        fields = dict(base)
        if len(prompts) == 2:
            fields.update(to_location='Ghansoli, Maharashtra', vehicle_number='MH48AG8552', items=[
                {'description': 'Mineral water 1L 12 pack', 'qty': '84 CASE'},
                {'description': 'Bisleri 20LTRJAR', 'qty': '6'},
                {'description': 'Total Qty', 'qty': '90'},
            ])
        return UnifiedIntakeResult(rows=[fields]), None

    cells = scan_invoice(FILE, extract, 'test-only', None, [])
    assert len(prompts) == 2 and 'items' in prompts[1]
    assert (cells['From'], cells['To']) == ('Thane', 'Ghansoli')
    assert (cells['Case'], cells['Jar'], cells['Vehicle Capacity']) == (84, 6, '9 MT')


def test_invoice_review_rejects_full_address_and_unconfirmed_quantities():
    from src.vijay_invoice_entry import validated_cells

    cells = {'Date': '2026-12-24', 'Invoice Number': 'MUMCIN270098706', 'Vehicle Number': 'MH48AG8552',
             'From': 'Thane', 'To': 'Vasai West', 'Customer Name': 'Test', 'Revenue Freight': 1000,
             'Branch': 'Andheri', 'Own / Outside': 'Own', 'Case': 0, 'Jar': 6}
    assert validated_cells(cells)['jars'] == 6
    with pytest.raises(ValueError, match='short locality'):
        validated_cells({**cells, 'To': 'Shop 1, Vasai West, Maharashtra'})
    with pytest.raises(ValueError, match='Complete Case'):
        validated_cells({**cells, 'Case': None})


def test_invoice_draft_restores_sources_and_edits_and_only_clears_on_success(tmp_path):
    from src.vijay_invoice_draft import DraftChanged, checkpoint_invoice_draft, load_invoice_draft

    url = f"sqlite:///{tmp_path / 'saved-draft.db'}"
    store = RequestStore(url)
    file = {'filename': 'test.pdf', 'mime_type': 'application/pdf', 'data': b'%PDF-original'}
    batch = {'id': 'draft-test', 'files': [file], 'items': [], 'duplicate_names': []}
    checkpoint_invoice_draft(store, batch, [])
    checkpoint_invoice_draft(store, batch, [{'file': file, 'cells': {'Invoice Number': 'TON123456789'}}])

    fresh_store = RequestStore(url)
    restored = load_invoice_draft(fresh_store)
    assert restored['items'][0]['file']['data'] == file['data']
    stale = load_invoice_draft(fresh_store)
    edited = [{'file': file, 'cells': {'Invoice Number': 'TON987654321'}}]
    checkpoint_invoice_draft(fresh_store, restored, edited)
    with pytest.raises(DraftChanged):
        checkpoint_invoice_draft(store, stale, stale['items'])
    assert load_invoice_draft(store)['items'][0]['cells']['Invoice Number'] == 'TON987654321'

    record = {'created_by': 'Vijay', 'report_scope': 'DTR', 'trip_date': date(2026, 12, 24),
              'vehicle_number': 'MH48AG8552', 'invoice_number': 'TON987654321', 'status': 'Verified',
              'dtr_data': {'LR No.': 'TON987654321'}, 'source_image': file['data'],
              'source_filename': file['filename'], 'source_mime_type': file['mime_type']}
    with pytest.raises(DraftChanged):
        save_invoice_batch(store, 'Vijay', batch['id'], [record], draft_version=stale['draft_version'])
    assert not store.dashboard_snapshot(include_payments=False)[0]

    save_invoice_batch(store, 'Vijay', batch['id'], [record], draft_version=restored['draft_version'])
    assert load_invoice_draft(fresh_store) is None
    saved, = store.dashboard_snapshot(include_payments=False)[0]
    assert store.get_evidence(saved['request_number'])['source_image'] == file['data']


def test_vijay_phone_scanner_reuses_a_read_and_flags_quantity_mismatch(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from src import vijay_phone_scanner as scanner

    calls = []
    response = scanner.InvoiceRead(rows=[scanner.Invoice(
        invoice_number='MUMCIN270098706', company_name='Bisleri', date='2026-12-24',
        vehicle_number='MH48AG8552', from_location='Vasai', to_location='Pune',
        printed_qty_total=90, items=[scanner.Product(description='Water 20LTR', qty=6)],
    )])

    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(text=response.model_dump_json())

    def client(**kwargs):
        assert kwargs['api_key'] == 'test-vijay-key'
        assert kwargs['http_options'].retry_options.attempts == 1
        return nullcontext(SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

    monkeypatch.setattr(scanner.genai, 'Client', client)
    scanner._read_once.clear()
    for _ in range(2):
        cells = scan_invoice(FILE, scanner.read_vijay_invoice, 'test-vijay-key', None, [], reread=False)
        assert cells['Invoice Number'] == 'MUMCIN270098706'
        assert cells['Case'] is None and cells['Jar'] is None
    assert len(calls) == 1
    assert calls[0]['config'].thinking_config.thinking_budget == 0
    scanner._read_once.clear()
