import datetime as dt
import json
from zoneinfo import ZoneInfo

import pytest

from src.records_store_v18 import RequestStore
from src.invoice_viewer import invoice_viewer_html


def test_receipt_batch_commits_together_and_rolls_back_on_invalid_trip(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'batch.db'}")
    first = store.create({'created_by':'Ashok', 'vehicle_number':'TEST1', 'trip_date':dt.date(2026,10,26), 'dtr_data':{'LR Status':'Pending'}})
    second = store.create({'created_by':'Vijay', 'vehicle_number':'TEST2', 'trip_date':dt.date(2026,10,26), 'dtr_data':{'LR Status':'Pending'}})
    with pytest.raises(ValueError):
        store.mark_invoice_receipts({first:True, 'ZZZ-missing':True}, 'Shyam')
    assert json.loads(store.get(first)['dtr_data'])['LR Status'] == 'Pending'
    with pytest.raises(ValueError, match='Only Shyam'):
        store.mark_invoice_receipts({first:True}, 'Ajit')
    assert store.mark_invoice_receipts({first:True, second:True}, 'Shyam') == 2
    assert json.loads(store.get(first)['dtr_data'])['LR Status'] == 'Received'
    assert json.loads(store.get(second)['dtr_data'])['LR Status'] == 'Received'
    assert store.mark_invoice_receipts({first:False, second:True}, 'Shyam') == 1
    assert json.loads(store.get(first)['dtr_data'])['LR Status'] == 'Pending'


def test_receipt_preserves_trip_and_bank_data_and_first_received_date(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'receipt.db'}")
    number = store.create({'created_by':'Ashok','branch':'Vadodara','trip_date':dt.date(2026,9,1),'vehicle_number':'MH1234',
        'invoice_number':'INV1','revenue':1234,'rtgs_advance':100,'source_image':b'evidence',
        'dtr_data':{'LR No.':'LR1','LR Status':'Pending','custom':'keep'},
        'rtgs_data':{'BNF_NAME':'Transporter','BENE_ACC_NO':'001234'}})
    before = store.get(number)
    for user in ('Sid','Ajit','Ashok','Nitish'):
        with pytest.raises(ValueError, match='Only Shyam'):
            store.mark_invoice_received(number, user)
    assert store.mark_invoice_received(number, 'Shyam')
    after = store.get(number)
    raw = json.loads(after['dtr_data'])
    assert raw['LR Status'] == 'Received'
    assert raw['Received Date'] == dt.datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()
    assert raw['custom'] == 'keep' and raw['LR No.'] == 'LR1'
    assert not store.mark_invoice_received(number, 'Shyam')
    assert store.get(number) == after
    for key in before:
        if key not in {'updated_at','dtr_data'}:
            assert before[key] == after[key]
    assert store.get_evidence(number)['source_image'] == b'evidence'
    from io import BytesIO
    import pandas as pd
    from src.trip_dtr_report import export_operational_dtr
    exported = pd.read_excel(BytesIO(export_operational_dtr(pd.DataFrame([raw]))))
    assert exported.iloc[0]['LR Status'] == 'Received'
    assert exported.iloc[0]['Received Date'].date().isoformat() == raw['Received Date']


@pytest.mark.parametrize('extra', [{'report_scope':'Expense'}, {'is_archived':True}, {'status':'Cancelled'}])
def test_receipt_rejects_nonactive_trips(tmp_path, extra):
    store = RequestStore(f"sqlite:///{tmp_path / 'receipt.db'}")
    number = store.create({'trip_date':dt.date(2026,10,1), 'vehicle_number':'MH1234', **extra})
    with pytest.raises(ValueError, match='active trip'):
        store.mark_invoice_received(number, 'Shyam')


def test_invoice_viewer_is_local_and_has_zoom_pan_rotate_controls():
    html = invoice_viewer_html(b'image', 'image/png')
    assert 'data:image/png;base64,aW1hZ2U=' in html
    assert 'Zoom in' in html and 'Zoom out' in html and 'Rotate clockwise' in html
    assert 'requestFullscreen' in html and 'onpointermove' in html
    assert 'https://' not in html


def test_record_action_order_and_receipt_tick():
    from pathlib import Path
    source = Path('app.py').read_text()
    start = source.index("action_names = ['edit']")
    end = source.index('record_widths =', start)
    actions = source[start:end]
    assert "append('balance')" not in actions and "append('upi')" not in actions
    assert actions.index("append('received')") < actions.index("append('delete')")
    assert "current_user == 'Vijay' and trip_record_count" in actions
    assert "if can_mark_receipt and not is_expense_record:" in source


@pytest.mark.parametrize('original', [{}, {'LR Status':'Pending', 'Received Date':''},
    {'LR Status':'In transit','Received Date':'2026-09-30'}])
def test_receipt_can_be_reversed_and_recorded_again(tmp_path, original):
    store = RequestStore(f"sqlite:///{tmp_path / 'toggle.db'}")
    number = store.create({'trip_date':dt.date(2026,10,1),'vehicle_number':'MH1234',
        'dtr_data':{**original,'other':'keep'}, 'revenue':1234})
    assert store.mark_invoice_received(number,'Shyam')
    with pytest.raises(ValueError, match='Only Shyam'):
        store.mark_invoice_received(number,'Sid',received=False)
    assert store.mark_invoice_received(number,'Shyam',received=False)
    row = store.get(number)
    assert json.loads(row['dtr_data']) == {**original,'other':'keep'}
    assert row['revenue'] == 1234
    assert not store.mark_invoice_received(number,'Shyam',received=False)
    assert store.get(number) == row
    assert store.mark_invoice_received(number,'Shyam')
    assert json.loads(store.get(number)['dtr_data'])['LR Status'] == 'Received'


def test_legacy_receipt_undo_uses_audit_snapshot(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'legacy.db'}")
    number = store.create({'trip_date':dt.date(2026,10,1),'vehicle_number':'MH1234',
        'dtr_data':{'LR Status':'Pending','Received Date':'','other':'keep'}})
    assert store.mark_invoice_received(number,'Shyam')
    raw = json.loads(store.get(number)['dtr_data'])
    raw.pop('_hard_copy_previous')
    raw['other'] = 'later edit'
    store.update(number,{'dtr_data':raw})
    assert store.mark_invoice_received(number,'Shyam',received=False)
    assert json.loads(store.get(number)['dtr_data']) == {'LR Status':'Pending','Received Date':'','other':'later edit'}


@pytest.mark.parametrize('member', ['Shyam', 'Vijay'])
def test_receipt_tick_saves_immediately_and_restores_checkbox_on_failure(tmp_path, member):
    import ast
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    db_url = f"sqlite:///{tmp_path / 'tick.db'}"
    store = RequestStore(db_url)
    number = store.create({'created_by': member, 'vehicle_number': 'TEST1', 'trip_date': dt.date(2026, 10, 26),
                           'dtr_data': {'LR Status': 'Pending'}})
    tree = ast.parse(Path('app.py').read_text())
    controls = '\n'.join(ast.unparse(node) for node in tree.body
                         if isinstance(node, ast.FunctionDef)
                         and node.name in {'save_invoice_receipt', 'render_invoice_receipt'})
    source = f"""
import json
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError
from src.records_store_v18 import RequestStore

current_user = {member!r}
store = RequestStore({db_url!r})
number = {number!r}
{controls}

def reject_save(*args, **kwargs):
    raise SQLAlchemyError('Database unavailable')

if st.session_state.get('reject_save'):
    store.mark_invoice_received = reject_save

@st.fragment
def records():
    received = json.loads(store.get(number)['dtr_data']).get('_hard_copy_received_by') in {{'Shyam', 'Vijay'}}
    key = f'receipt_draft_{{number}}'
    st.session_state[key] = received
    status, action = st.columns(2)
    with action:
        render_invoice_receipt(number, key, received, status.empty())

records()
"""
    app = AppTest.from_string(source).run()
    assert not app.button
    assert 'LR Pending' in app.markdown[0].value

    app.checkbox[0].check().run()
    assert not app.exception
    assert json.loads(store.get(number)['dtr_data'])['LR Status'] == 'Received'
    assert 'LR Received' in app.markdown[0].value
    assert AppTest.from_string(source).run().checkbox[0].value

    app.session_state['reject_save'] = True
    app.run()
    app.checkbox[0].uncheck().run()
    assert not app.exception
    assert app.checkbox[0].value
    assert 'LR Received' in app.markdown[0].value
    assert json.loads(store.get(number)['dtr_data'])['LR Status'] == 'Received'

    app.session_state['reject_save'] = False
    app.run()
    app.checkbox[0].uncheck().run()
    assert not app.exception
    assert json.loads(store.get(number)['dtr_data'])['LR Status'] == 'Pending'
    assert 'LR Pending' in app.markdown[0].value


def test_vijay_receipt_is_limited_to_his_trips_and_shared_with_shyam(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'vijay-receipts.db'}")
    trip = {'trip_date': dt.date(2026, 12, 1), 'vehicle_number': 'TEST1'}
    own = store.create({**trip, 'created_by': 'Vijay', 'report_scope': 'DTR',
                        'dtr_data': {'_vijay_workbook': True}})
    other = store.create({**trip, 'created_by': 'Ashok'})
    expense = store.create({**trip, 'created_by': 'Vijay', 'report_scope': 'Expense'})

    with pytest.raises(ValueError, match='own records'):
        store.mark_invoice_received(other, 'Vijay')
    with pytest.raises(ValueError, match='active trip'):
        store.mark_invoice_received(expense, 'Vijay')

    assert store.mark_invoice_received(own, 'Vijay')
    data = json.loads(store.get(own)['dtr_data'])
    assert data['LR Status'] == 'Received'
    assert data['Received Date'] == dt.datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()
    assert data['_hard_copy_received_by'] == 'Vijay'
    assert not store.mark_invoice_received(own, 'Shyam')
    assert store.mark_invoice_received(own, 'Shyam', received=False)
    assert json.loads(store.get(own)['dtr_data']) == {'_vijay_workbook': True}
