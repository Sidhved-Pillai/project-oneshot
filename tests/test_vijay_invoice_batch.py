from datetime import date

import pytest

from src.ai_intake import UnifiedIntakeResult
from src.request_store import RequestStore
from src.vijay_invoice_batch import invoice_conflicts, save_invoice_batch, scan_invoice


FILE = {'filename': 'test.pdf', 'mime_type': 'application/pdf', 'data': b'%PDF-test'}


def test_scan_uses_invoice_fields_and_classifies_quantities():
    def extract(key, mode, instructions, files, model, high_detail):
        assert mode == 'ENTRY' and files == [FILE] and high_detail
        return UnifiedIntakeResult(rows=[{
            'company_name': 'Bisleri', 'date': '2026-12-24', 'invoice_number': 'MUMCIN270098706',
            'vehicle_number': 'mh 48 ag 8552', 'from_location': 'Vasai', 'to_location': 'Test destination',
            'customer_name': 'Test customer', 'revenue': 99999,
            'items': [{'description': '20 L jar', 'quantity': 5}, {'description': 'Water 1L', 'quantity': 12}],
        }]), None

    cells = scan_invoice(FILE, extract, 'test-only', None, [])
    assert cells['Date'] == '2026-12-24'
    assert cells['Invoice Number'] == 'MUMCIN270098706'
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
    with pytest.raises(ValueError, match='already present'):
        save_invoice_batch(store, 'Vijay', 'batch-2', [payload('INV003'), payload('inv001')])
    rows, *_ = store.dashboard_snapshot(include_payments=False, include_logs=False)
    assert {row['invoice_number'] for row in rows} == {'INV001', 'INV002'}
    assert all(store.get_evidence(row['request_number'])['source_image'] == FILE['data'] for row in rows)
    assert invoice_conflicts(['inv-001', 'INV003', 'inv003'], rows) == {0, 2}
