import datetime as dt
from io import BytesIO
from pathlib import Path
import json

from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from src.request_store import RequestStore
from src.vijay_workbook import prepare_upload_records, read_workbook
from tests.test_report_studio import apply, report_source


def legacy_workbook_app():
    """Mount the retired workbook UI in the app for migration regression tests."""
    source = Path('app.py').read_text()
    marker = '            render_invoice_entry(store,'
    start = source.index(marker)
    stop = source.index('        else:', start)
    source = source[:start] + (
        '            from src.vijay_workbook_ui import render_workbook\n'
        '            render_workbook(store, current_user, vijay_workbook_payload)\n'
    ) + source[stop:]
    return AppTest.from_string(source, default_timeout=30)


def test_vijay_spreadsheet_publish_and_report_routing(tmp_path, monkeypatch):
    path = tmp_path / 'vijay.db'
    db_url = f'sqlite:///{path}'
    monkeypatch.setenv('DATABASE_URL', db_url)
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    workbook = Workbook()
    workbook.active.append([
        'Sr. No.', 'Date', 'Invoice No.', 'Vehicle No.', 'From', 'Customer Name',
        'To', 'Vehicle Capacity', 'Case', 'Jar', 'Revenue Freight', 'Deisel Amount',
        'RTGS', 'Toll', 'Unloading expense', 'Repair & Maintaence',
    ])
    workbook.active.append([
        1, dt.date(2026, 11, 10), 'VJ-0001', 'MH04HD4001', 'Andheri', 'Test Customer',
        'Pune', '10 Ton', 15, 10, 1000, '₹100', 200, '-', 30, 60,
    ])
    content = BytesIO()
    workbook.save(content)
    rows = read_workbook('trips.xlsx', content.getvalue())
    store = RequestStore(db_url)
    store.save_workbook_draft('Vijay', None, {
        'name': 'trips.xlsx', 'size': len(content.getvalue()), 'rows': rows,
        'published': False, 'id': 'test-workbook',
    })
    app = legacy_workbook_app()
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Vijay'
    app.session_state['is_special_member'] = False
    app.run()
    assert not app.exception
    assert not app.get('expander') or all('need review' not in item.label for item in app.expander)
    assert not any(button.label in {'Clear All', 'Retry Autosave'} for button in app.button)
    assert not app.get('data_editor')
    assert not store.dashboard_snapshot(include_payments=False, include_logs=False)[0]
    next(button for button in app.button if button.label == 'Send to Records').click().run()
    assert not app.exception
    assert not app.error, [item.value for item in app.error]
    assert not app.text, [item.value for item in app.text]
    saved, *_ = store.dashboard_snapshot(include_payments=False, include_logs=False)
    trip, = [row for row in saved if row['report_scope'] == 'DTR']
    expense, = [row for row in saved if row['report_scope'] == 'Expense']
    assert trip['created_by'] == expense['created_by'] == 'Vijay'
    assert trip['rtgs_advance'] == 200 and trip['diesel_advance'] == 100
    assert trip['amount'] == 330 and trip['balance_amount'] == 670
    assert expense['amount'] == 60 and expense['invoice_number'] == 'VJ-0001'
    assert json.loads(expense['dtr_data'])['categories']['Repair and maintenance'] == 60
    notice = next(message for message in app.get('toast') if message.value == '2 records saved in Records.')
    assert notice.proto.duration == 5
    app.run()
    assert not any(button.label == 'Send to Records' for button in app.button)
    assert store.load_workbook_draft('Vijay') == (None, None)
    new_entry = next(tab for tab in app.tabs if tab.label == 'New Entry')
    assert any(upload.proto.label == 'Upload Excel File' for upload in new_entry.get('file_uploader'))

    records = next(tab for tab in app.tabs if tab.label == 'Records')
    for widget in records.date_input:
        widget.set_value(dt.date(2026, 11, 10))
    next(button for button in records.button if button.label == 'Apply Filters').click().run()
    records = next(tab for tab in app.tabs if tab.label == 'Records')
    assert not any(button.proto.label == 'Download Excel' for button in records.get('download_button'))
    receipt = app.checkbox(key=f"receipt_draft_{trip['request_number']}")
    receipt.check().run()
    assert not app.exception
    assert app.checkbox(key=f"receipt_draft_{trip['request_number']}").value
    receipt_data = json.loads(store.get(trip['request_number'])['dtr_data'])

    reports = AppTest.from_string(report_source(path)).run()
    apply(reports, 'DTR')
    review = reports.dataframe[0].value
    uploaded, = review.loc[review['Customer Name'] == 'Test Customer'].to_dict('records')
    assert tuple(float(uploaded[field]) for field in ('Case', 'Jar', 'Unloading Expense')) == (15, 10, 30)
    assert uploaded['LR Status'] == 'Received'
    assert uploaded['Received Date'] == receipt_data['Received Date']
    assert 'Repair and maintenance' in ' '.join(review['Remark'])
    apply(reports, 'RTGS')
    rtgs = reports.session_state['_rtgs_badge_table']['frame']
    assert rtgs['Invoice No.'].tolist() == ['TEST-INV']


def test_vijay_previous_months_allow_blank_trip_fields_and_spreadsheet_dashes():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(['Date', 'Invoice No', 'Vehicle No', 'From', 'To', 'Customer Name',
                  'Revenue Frieght', 'Diesal Amount', 'Toll', 'Case'])
    sheet.append([dt.date(2026, 4, 2), None, None, None, 'Pune', None, 1500, '-', '—', '–'])
    sheet.append([dt.date(2026, 6, 19), 'INV-2', 'MH04HD4001', 'Andheri', None, None,
                  '-', 200, None, None])
    content = BytesIO()
    workbook.save(content)
    april, june = [prepare_upload_records(row)[0]
                   for row in read_workbook('previous-months.xlsx', content.getvalue())]
    assert [april['date'], june['date']] == [dt.date(2026, 4, 2), dt.date(2026, 6, 19)]
    assert (april['invoice_number'], april['vehicle_number'], april['from_location']) == ('', '', '')
    assert (april['revenue'], april['diesel_advance'], april['toll_expense'], april['cases']) == (1500, 0, 0, 0)
    assert (june['revenue'], june['diesel_advance']) == (0, 200)
