import datetime as dt

import pytest

from src.case_jar import bisleri_invoice_candidates, case_jar_totals, is_bisleri_invoice
from src.ai_intake import UnifiedIntakeRow, merge_same_trip_intake_rows
from tests.test_batched_interactions import trip_app
from tests.test_photo_autofill import functions as autofill_functions


def test_kill_bill_rules_classify_20_ltr_and_sum_printed_quantities():
    assert case_jar_totals([
        {'description':'Bisleri Water 200ML 48 MRP', 'qty':'60.00'},
        {'description':'Bisleri Water 500ML', 'qty':240},
        {'description':'Bisleri Water 1.0LTR', 'qty':215},
        {'description':'Bisleri Water 20 LTR', 'qty':'50.00'},
        {'description':'Bisleri 20-LTR', 'quantity':'1,000'},
        {'description':'Bisleri 20.LTR', 'qty':10},
    ]) == (515, 1060)
    assert case_jar_totals([{'description':'Bisleri 20 LTR','qty':20}]) == (0,20)
    assert case_jar_totals([{'description':'Bisleri 200LTR','qty':12}]) == (12,0)
    assert case_jar_totals([]) == (None,None)
    assert case_jar_totals([{'description':'Water','qty':None}]) == (None,None)


def test_multiple_vijay_invoices_keep_every_product_row_once():
    rows = [UnifiedIntakeRow(invoice_number='MUMCIN270000001', items=[{'description':'Water 20 LTR','qty':10}]),
            UnifiedIntakeRow(invoice_number='MUMCIN270000002', items=[{'description':'Water 500ML','qty':30}])]
    merged = merge_same_trip_intake_rows(rows)
    assert len(merged.items) == 2
    assert case_jar_totals(merged.items) == (30,10)
    assert len(rows[0].items) == 1


def test_vijay_case_jar_fields_are_optional_and_other_logins_unchanged():
    app = trip_app('Vijay')
    assert not app.exception
    assert app.session_state['test_returned_values']['cases'] is None
    assert app.session_state['test_returned_values']['jars'] is None
    next(w for w in app.number_input if w.label == 'Case').set_value(250).run()
    assert not app.exception
    assert app.session_state['test_returned_values']['cases'] == 250
    other = trip_app('Nitish')
    assert not any(w.label in ('Case','Jar') for w in other.number_input)


def test_ajit_case_jar_fields_match_vijay_position_and_accept_values():
    app = trip_app('Ajit')
    assert not app.exception
    labels = [w.label for w in app.number_input]
    assert labels.index('Case') < labels.index('Jar')
    assert app.session_state['test_returned_values']['cases'] is None
    assert app.session_state['test_returned_values']['jars'] is None
    next(w for w in app.number_input if w.label == 'Case').set_value(42).run()
    next(w for w in app.number_input if w.label == 'Jar').set_value(8).run()
    assert not app.exception
    assert app.session_state['test_returned_values']['cases'] == 42
    assert app.session_state['test_returned_values']['jars'] == 8


def test_ajit_invoice_rows_autofill_case_jar_without_vijay_invoice_rules():
    row = UnifiedIntakeRow(date='2026-11-20', invoice_number='AJIT-123', items=[
        {'description': 'Water 500ML', 'qty': 42},
        {'description': 'Water 20 LTR', 'qty': 8},
    ])
    scope, state = autofill_functions(lambda *args: (type('Result', (), {'rows': [row]})(), None))
    scope['current_user'] = 'Ajit'
    scope['case_jar_totals'] = case_jar_totals
    scope['as_date'] = dt.date.fromisoformat
    scope['OPERATIONS_START'] = dt.date(2026, 1, 1)
    scope['autofill']([{'filename': 'invoice.jpg', 'mime_type': 'image/jpeg', 'data': b'test'}], '', 'trip_0')
    assert state['trip_0_cases'] == 42
    assert state['trip_0_jars'] == 8
    assert state['trip_0_invoice_number'] == 'AJIT-123'


@pytest.mark.parametrize("user", ["Ajit", "Nitish", "Manish", "Ashok"])
def test_two_bisleri_uploads_autofill_and_save_quantities_by_invoice(user):
    from types import SimpleNamespace

    from src.case_jar import bisleri_invoice_quantities
    from src.invoice_numbers import (
        combined_invoice_number, normalized_invoice_numbers,
        reconcile_sequential_invoice_series, verified_bisleri_invoice_numbers,
    )

    def extract(_key, _mode, _instruction, files, _model):
        if files[0]['data'] == b'support':
            return SimpleNamespace(rows=[]), None
        index = int(files[0]['data'])
        row = UnifiedIntakeRow(
            company_name='Bisleri International Private Limited',
            date='2026-11-20',
            invoice_number=f'MUMCIN27000000{index}',
            invoice_numbers=[f'MUMCIN27000000{index}', '8400'] if scope['current_user'] == 'Manish' else [],
            items=[{'description': 'Water 500ML', 'qty': index * 40},
                   {'description': 'Water 20 LTR', 'qty': index * 5}],
        )
        return SimpleNamespace(rows=[row]), None

    scope, state = autofill_functions(extract)
    scope.update(
        current_user=user, case_jar_totals=case_jar_totals,
        bisleri_invoice_quantities=bisleri_invoice_quantities,
        bisleri_invoice_candidates=bisleri_invoice_candidates, is_bisleri_invoice=is_bisleri_invoice,
        merge_same_trip_intake_rows=merge_same_trip_intake_rows,
        combined_invoice_number=combined_invoice_number,
        normalized_invoice_numbers=normalized_invoice_numbers,
        reconcile_sequential_invoice_series=reconcile_sequential_invoice_series,
        verified_bisleri_invoice_numbers=verified_bisleri_invoice_numbers,
        canonical_vijay_location=lambda value: value,
        as_date=dt.date.fromisoformat, OPERATIONS_START=dt.date(2026, 1, 1),
        parse_month_date=lambda value, _today: dt.date.fromisoformat(value),
    )
    files = [{'filename': f'{index}.jpg', 'mime_type': 'image/jpeg', 'data': data}
             for index, data in enumerate([b'2', b'support', b'1', b'2'])]
    if user == 'Manish':
        state['test_invoice_number'] = 'MUMCIN270000002'
    scope['autofill'](files, '', 'test')
    scope['current_user'] = 'Vijay'
    scope['autofill'](files[:1] + files[2:3], '', 'vijay')
    assert 'vijay_bisleri_invoices' not in state
    assert (state['vijay_cases'], state['vijay_jars']) == (120, 15)
    scope['current_user'] = user
    app = trip_app(user, initial_state=state)
    assert not app.exception
    assert {w.label: w.value for w in app.text_input if w.label.startswith('Invoice No.')} == {
        'Invoice No. 1': 'MUMCIN270000002', 'Invoice No. 2': 'MUMCIN270000001',
    }
    assert {w.label: w.value for w in app.number_input if w.label.startswith(('Case', 'Jar'))} == {
        'Case 1': 80, 'Jar 1': 10, 'Case 2': 40, 'Jar 2': 5,
    }
    next(w for w in app.number_input if w.label == 'Jar 2').set_value(7).run()
    saved = app.session_state['test_payload']['dtr_data']
    assert saved['Invoice No.'] == 'MUMCIN270000002 / MUMCIN270000001'
    assert (saved['Invoice No. 2'], saved['Case 2'], saved['Jar 2']) == ('MUMCIN270000001', 40, 7)
    assert (saved['Case'], saved['Jar']) == (120, 17)

    scope['autofill'](files[:1], '', 'test')
    assert state['test_bisleri_invoices'] == ([('MUMCIN270000002', 80, 10)] if user == 'Manish' else [])
    expected_totals = (80, 10) if user in ('Manish', 'Ajit') else (None, None)
    assert (state['test_cases'], state['test_jars']) == expected_totals


def test_manish_single_bisleri_upload_shows_and_saves_case_and_jar():
    from types import SimpleNamespace

    def extract(_key, _mode, _instruction, files, _model):
        row = UnifiedIntakeRow(
            company_name='Bisleri International Private Limited' if files[0]['data'] == b'bisleri' else 'Other Company',
            date='2026-11-20', invoice_number='DEL-12345',
            items=[{'description': 'Water 500ML', 'qty': 42},
                   {'description': 'Water 20 LTR', 'qty': 8}],
        )
        return SimpleNamespace(rows=[row]), None

    scope, state = autofill_functions(extract)
    scope.update(
        current_user='Manish', case_jar_totals=case_jar_totals,
        bisleri_invoice_candidates=bisleri_invoice_candidates, is_bisleri_invoice=is_bisleri_invoice,
        as_date=dt.date.fromisoformat, OPERATIONS_START=dt.date(2026, 1, 1),
    )
    company_only = {'test_company_name': 'Bisleri International Private Limited'}
    app = trip_app('Manish', initial_state=company_only)
    assert not any(w.label in ('Case', 'Jar') for w in app.number_input)

    upload = {'filename': 'invoice.jpg', 'mime_type': 'image/jpeg', 'data': b'bisleri'}
    scope['autofill']([upload], '', 'test')
    app = trip_app('Manish', initial_state=state)
    assert not app.exception
    assert {w.label: w.value for w in app.number_input if w.label in ('Case', 'Jar')} == {'Case': 42, 'Jar': 8}
    saved = app.session_state['test_payload']['dtr_data']
    assert (saved['Invoice No.'], saved['Case'], saved['Jar']) == ('DEL-12345', 42, 8)

    scope['autofill']([{**upload, 'data': b'other'}], '', 'test')
    app = trip_app('Manish', initial_state=state)
    assert not any(w.label in ('Case', 'Jar') for w in app.number_input)
