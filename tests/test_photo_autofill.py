import ast
import datetime as dt
import hashlib
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from src.dtr_dates import parse_dtr_date


def functions(extract):
    tree = ast.parse(Path('app.py').read_text())
    selected = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in
                {'evidence', 'autofill', 'retry_evidence', 'file_values', 'capture_photo', 'sync_bisleri_invoice_fields'}]
    state = {}
    st = SimpleNamespace(session_state=state, spinner=lambda *a: nullcontext(),
                         error=lambda *a: None, warning=lambda *a: None, success=lambda *a: None)
    from src.invoice_numbers import vijay_invoice_numbers
    from src.vijay_freight import master_customer, normalize_origin
    scope = dict(st=st, vijay_invoice_numbers=vijay_invoice_numbers,
                 master_customer=master_customer, normalize_origin=normalize_origin, hashlib=hashlib, dt=dt, current_user='Nitish', secret=lambda name: 'test',
                 parse_dtr_date=parse_dtr_date,
                 allowed_entry_branches=['Pune'], normalization_rows=[], PRIORITY_FIELDS=[],
                 scan_context=lambda instruction,*args:instruction,
                 recover_entry_fields=lambda result,*args:result,
                 extract_intake=extract, should_autofill_field=lambda *a: True,
                 normalized_invoice_numbers=lambda v: v, clean_text=lambda v: str(v or ''))
    exec(compile(ast.Module(body=selected, type_ignores=[]), 'app.py', 'exec'), scope)
    return scope, state


def test_confirmed_camera_photo_is_used_for_autofill_and_saved_evidence():
    calls = []
    row = SimpleNamespace(model_dump=lambda: {'vehicle_number':'MH12AB1234'}, invoice_numbers=[], lr_invoice_number='')
    def extract(*args):
        calls.append(args)
        return SimpleNamespace(rows=[row]), None
    scope, state = functions(extract)
    photo = SimpleNamespace(name='camera.jpg', type='image/jpeg', getvalue=lambda: b'photo-bytes')
    files = scope['evidence']([photo], None)
    scope['autofill'](files, '', 'trip_0')
    assert state['trip_0_vehicle_number'] == 'MH12AB1234'
    assert calls[0][3] == files
    assert scope['file_values'](files)['source_image'] == b'photo-bytes'
    scope['autofill'](files, '', 'trip_0')
    assert len(calls) == 1


def test_failed_photo_can_be_retried_without_repeated_background_requests():
    calls = []
    def extract(*args):
        calls.append(args)
        raise RuntimeError('temporary extraction failure')
    scope, state = functions(extract)
    files = [{'filename':'camera.jpg', 'mime_type':'image/jpeg', 'data':b'photo'}]
    scope['autofill'](files, '', 'trip_0')
    assert 'trip_0_evidence_hash' not in state
    scope['autofill'](files, '', 'trip_0')
    assert len(calls) == 1
    scope['retry_evidence']('trip_0')
    scope['autofill'](files, '', 'trip_0')
    assert len(calls) == 2


def test_removing_evidence_restores_autofill_but_preserves_edits():
    from src.entry_state import reconcile_trip_evidence, remember_trip_autofill, trip_field_values

    state = {'trip_0_date': dt.date(2026, 10, 1), 'trip_0_customer_name': 'Manual customer'}
    assert reconcile_trip_evidence(state, 'trip_0', ('invoice', 'cheque')) == (False, {})
    before = trip_field_values(state, 'trip_0')
    extracted = {
        'trip_0_date': dt.date(2026, 9, 30),
        'trip_0_vehicle_number': 'MH12AB1234',
        'trip_0_from_location': 'Pune',
        'trip_0_invoice_number': 'INV-1',
        'trip_0_invoice_number_2': 'INV-2',
        'trip_0_cases_2': 40.0,
        'trip_0_bisleri_invoices': [('INV-2', 40, None)],
        'trip_0_remarks': 'Invoice route',
    }
    state.update(extracted)
    remember_trip_autofill(state, 'trip_0', before, extracted)
    state['trip_0_vehicle_number'] = 'MH12AB5678'

    assert reconcile_trip_evidence(state, 'trip_0', ('cheque', 'invoice')) == (False, {})
    removed, edited = reconcile_trip_evidence(state, 'trip_0', ('cheque',))
    assert removed and edited == {'trip_0_vehicle_number': 'MH12AB5678'}
    assert state['trip_0_date'] == dt.date(2026, 10, 1)
    assert state['trip_0_customer_name'] == 'Manual customer'
    assert state['trip_0_from_location'] == ''
    assert state['trip_0_invoice_number'] == ''
    assert state['trip_0_invoice_number_2'] == ''
    assert state['trip_0_cases_2'] is None
    assert state['trip_0_bisleri_invoices'] == []
    assert state['trip_0_remarks'] == ''


def test_new_entry_clears_autofill_when_upload_is_removed(tmp_path, monkeypatch):
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.testing.v1 import AppTest
    from src.ai_intake import DTRIntakeRow

    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{tmp_path / "evidence.db"}')
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda *args: None)
    monkeypatch.setattr('src.invoice_recovery_v4.recover_entry_fields', lambda result, *args: result)
    row = DTRIntakeRow(company_name='Bisleri International Private Limited', branch='Pune',
                       vehicle_number='MH12AB1234', from_location='Talegaon', to_location='Wada',
                       invoice_number='INV-1', date='2026-10-01')
    monkeypatch.setattr('src.ai_intake_v8.extract_intake', lambda *args: (SimpleNamespace(rows=[row]), None))
    uploads = []
    uploader = DeltaGenerator.file_uploader

    def file_uploader(self, label, *args, **kwargs):
        if kwargs.get('key') == 'trip_0_upload':
            return list(uploads)
        return uploader(self, label, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, 'file_uploader', file_uploader)
    app = AppTest.from_file('app.py', default_timeout=20)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Nitish'
    app.run()
    app.text_input(key='trip_0_customer_name').set_value('Manual customer').run()
    original_date = app.date_input(key='trip_0_date').value

    uploads.append(SimpleNamespace(file_id='invoice', name='invoice.pdf',
                                   type='application/pdf', getvalue=lambda: b'invoice'))
    app.run()
    assert not app.exception
    assert app.text_input(key='trip_0_invoice_number').value == 'INV-1'
    assert app.selectbox(key='trip_0_from_location').value == 'Talegaon'
    app.text_input(key='trip_0_vehicle_number').set_value('MH12AB5678').run()

    uploads.clear()
    app.run()
    assert not app.exception
    assert app.text_input(key='trip_0_invoice_number').value == ''
    assert app.selectbox(key='trip_0_from_location').value in (None, '')
    assert app.selectbox(key='trip_0_to_location').value in (None, '')
    assert app.date_input(key='trip_0_date').value == original_date
    assert app.text_input(key='trip_0_vehicle_number').value == 'MH12AB5678'
    assert app.text_input(key='trip_0_customer_name').value == 'Manual customer'
