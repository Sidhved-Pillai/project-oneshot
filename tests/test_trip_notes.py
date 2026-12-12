import datetime as dt

import pytest
from streamlit.testing.v1 import AppTest

from src.trip_notes_store import RequestStore


def make_trip(store, **fields):
    return store.create({
        'trip_date': dt.date.today(), 'vehicle_number': 'MH42AR9171',
        'from_location': 'Talegaon', 'to_location': 'Hadapsar', 'branch': 'Pune',
        'notes': 'Existing trip remarks', 'dtr_data': {'LR Status': 'Pending'},
        **fields,
    })


def test_private_note_persists_and_keeps_trip_data_separate(tmp_path):
    url = f"sqlite:///{tmp_path / 'notes.db'}"
    store = RequestStore(url)
    trip_number = make_trip(store)
    original = store.get(trip_number)
    expense_number = make_trip(store, report_scope='Expense')
    archived_number = make_trip(store, is_archived=True)
    cancelled_number = make_trip(store, status='Cancelled')
    for number in [expense_number, archived_number, cancelled_number, 'missing']:
        with pytest.raises(ValueError, match='active trip'):
            store.change_trip_note(number, 'Shyam', 'Private note')

    for text in [' ', 'a' * 501, '🚚' * 251]:
        with pytest.raises(ValueError, match='500'):
            store.change_trip_note(trip_number, 'Shyam', text)

    store.change_trip_note(trip_number, 'Shyam', 'First line\nSecond line')
    reopened = RequestStore(url)
    assert reopened.trip_numbers_with_notes([trip_number, expense_number], 'Shyam') == {trip_number}
    first = reopened.get_trip_note(trip_number, 'Shyam')
    assert first['note'] == 'First line\nSecond line'
    assert reopened.trip_remarks([trip_number, expense_number], 'Shyam') == {trip_number: first['note']}
    with pytest.raises(ValueError, match='Only Shyam'):
        reopened.get_trip_note(trip_number, 'Sid')
    with pytest.raises(ValueError, match='Only Shyam'):
        reopened.trip_numbers_with_notes([trip_number], 'Ajit')
    with pytest.raises(ValueError, match='Only Shyam'):
        reopened.trip_remarks([trip_number], 'Sid')
    with pytest.raises(ValueError, match='Only Shyam'):
        reopened.change_trip_note(trip_number, 'Ajit', None)

    reopened.change_trip_note(trip_number, 'Shyam', 'Edited')
    assert store.get_trip_note(trip_number, 'Shyam') == {**first, 'note': 'Edited'}
    assert store.get(trip_number) == original
    reopened.change_trip_note(trip_number, 'Shyam', None)
    assert store.get_trip_note(trip_number, 'Shyam') is None


def test_records_notes_button_is_only_visible_to_shyam(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'records.db'}"
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    monkeypatch.setattr('src.audit_ui.render_logs', lambda *args: None)
    store = RequestStore(url)
    trip_number = make_trip(store, created_by='Sid', company_name='Saint Gobain')
    app = AppTest.from_file('app.py', default_timeout=30)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Shyam'
    app.run()
    assert not app.exception
    assert app.button(key=f'trip_note_add_{trip_number}').label == 'Add Notes'

    store.change_trip_note(trip_number, 'Shyam', 'Private note')
    app = AppTest.from_file('app.py', default_timeout=30)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Shyam'
    app.run()
    assert not app.exception
    assert app.button(key=f'trip_note_view_{trip_number}').label == 'View Note'

    sid = AppTest.from_file('app.py', default_timeout=30)
    sid.session_state['authenticated'] = True
    sid.session_state['authenticated_user'] = 'Sid'
    sid.run()
    assert not sid.exception
    assert not any(button.label in ('Add Notes', 'View Note') for button in sid.button)


def test_shyam_dtr_remarks_update_in_report_and_export(tmp_path):
    from io import BytesIO

    from openpyxl import load_workbook

    from src.trip_dtr_report import SHYAM_REMARKS, edited_dtr_frame, export_operational_dtr
    from tests.test_report_filters import run
    from tests.test_report_studio import report_source

    path = tmp_path / 'report-notes.db'
    source = report_source(path, user='Shyam')
    app = AppTest.from_string(source).run()
    assert not app.exception
    assert app.dataframe[0].value[SHYAM_REMARKS].tolist() == ['']

    store = RequestStore(f'sqlite:///{path}')
    number = store.list()[0]['request_number']
    text = '=1+1\nInclude waiting charges.'
    store.change_trip_note(number, 'Shyam', text)
    app.button(key='trip_note_report_refresh').click()
    run(app)
    assert not app.exception
    assert app.dataframe[0].value[SHYAM_REMARKS].tolist() == [text]

    edited = edited_dtr_frame(app.dataframe[0].value)
    sheet = load_workbook(BytesIO(export_operational_dtr(edited)))['DTR']
    assert sheet.cell(1, sheet.max_column).value == SHYAM_REMARKS
    cell = sheet.cell(2, sheet.max_column)
    assert cell.value == text and cell.data_type == 's' and cell.alignment.wrap_text

    store.change_trip_note(number, 'Shyam', None)
    app.button(key='trip_note_report_refresh').click()
    run(app)
    assert not app.exception
    assert app.dataframe[0].value[SHYAM_REMARKS].tolist() == ['']

    sid = AppTest.from_string(report_source(tmp_path / 'sid-notes.db')).run()
    assert not sid.exception and SHYAM_REMARKS not in sid.dataframe[0].value
