import ast
import datetime as dt
import json
from pathlib import Path
import pytest

from streamlit.testing.v1 import AppTest
from src.records_store_v15 import RequestStore
from src.record_filters_v2 import filter_record_type, RECORD_TYPES


def test_both_returns_all_records_without_modifying_source():
    rows=[{'report_scope':'Both'}, {'report_scope':'Expense'}]
    assert 'Both' in RECORD_TYPES
    assert filter_record_type(rows,'Both') == rows
    assert filter_record_type(rows,'Both') is not rows


def test_legacy_repair_preserves_identity_evidence_payments_and_is_idempotent(tmp_path):
    store=RequestStore(f"sqlite:///{tmp_path / 'years.db'}")
    number=store.create({'trip_date':dt.date(2016,10,12), 'vehicle_number':'MH1234',
        'created_by':'Vijay','revenue':1234,'rtgs_advance':500,'rtgs_done':True,
        'source_image':b'invoice','invoice_number':'INV2016',
        'dtr_data':{'Date':'2016-10-12','Revenue':1234},
        'rtgs_data':{'BENE_ACC_NO':'001234','REMARK':'1234 Pune to Mumbai 12 10 2016 TA'}})
    leap=store.create({'trip_date':dt.date(2024,2,29),'vehicle_number':'leap'})
    result=store.repair_legacy_years()
    assert result['repaired']==[number] and result['skipped']==[leap]
    row=store.get(number)
    assert row['trip_date']==dt.date(2026,10,12)
    assert row['rtgs_done'] is True and row['rtgs_advance']==500
    assert row['invoice_number']=='INV2016'
    assert store.get_evidence(number)['source_image']==b'invoice'
    assert json.loads(row['rtgs_data'])['BENE_ACC_NO']=='001234'
    assert '12 10 2026' in json.loads(row['rtgs_data'])['REMARK']
    assert store.repair_legacy_years()['repaired']==[]


def dialog_app():
    tree=ast.parse(Path('app.py').read_text())
    selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {'finish_trip_save','confirm_trip_month','dismiss_trip_month'}]
    source='''
import streamlit as st
import datetime as dt
from src.entry_duplicate_ui import REVIEW_KEY
from src.entry_duplicates import EntryDuplicateReview
from sqlalchemy.exc import SQLAlchemyError
current_user='Nitish'
clean_text=lambda value: str(value or '').strip()
st.session_state.setdefault('_saved',[])
class Store:
    def create_trip(self,payload,approved):
        assert not approved
        st.session_state['_saved'].append(payload)
        return 'REQ1'
store=Store()
audit_action=lambda *args:None
request_label=lambda *args:'Trip'
'''+ '\n'.join(ast.unparse(n) for n in selected)+'''
st.text_input('Draft',key='draft')
if st.button('Save'):
    st.session_state['_dialog_open'] = True
if st.session_state.get('_dialog_open'):
    confirm_trip_month({'trip_date':dt.date(2026,6,12),'created_by':'Nitish','invoice_number':'INV1','dtr_data':{}},0)
'''
    return AppTest.from_string(source).run()


def test_no_keeps_draft_and_yes_saves_once():
    app=dialog_app()
    app.text_input[0].set_value('Keep my entry').run()
    next(b for b in app.button if b.label=='Save').click().run()
    assert any('June 2026' in item.value for item in app.markdown)
    next(b for b in app.button if b.label=='No').click().run()
    assert not app.exception and len(app.session_state['_saved'])==0
    assert app.text_input[0].value=='Keep my entry'
    next(b for b in app.button if b.label=='Save').click().run()
    next(b for b in app.button if b.label=='Yes').click().run()
    assert not app.exception and len(app.session_state['_saved'])==1
    assert app.session_state['_saved'][0]['trip_date']==dt.date(2026,6,12)


@pytest.mark.parametrize('invoice', [None, '', '   ', '\t\n'])
def test_new_trip_rejects_missing_invoice_before_building_or_saving(invoice):
    tree = ast.parse(Path('app.py').read_text())
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name in {'trip_payload', 'finish_trip_save'}]
    errors = []
    from types import SimpleNamespace
    namespace = {'clean_text': lambda value: str(value or '').strip(),
                 'st': SimpleNamespace(error=errors.append)}
    exec(compile(ast.Module(body=functions, type_ignores=[]), 'app.py', 'exec'), namespace)
    with pytest.raises(ValueError, match='Invoice number is required'):
        namespace['trip_payload']({'invoice_number': invoice}, [])
    namespace['finish_trip_save']({'invoice_number': invoice}, 0)
    assert errors == ['Invoice number is required before saving a trip.']


def test_manual_entry_remembers_location_after_confirming_prior_month(tmp_path, monkeypatch):
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    from streamlit.testing.v1.element_tree import Selectbox

    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{tmp_path / 'entry.db'}")
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda *args: None)
    original_widget_state = Selectbox._widget_state.fget

    def widget_state(widget):
        # AppTest 1.50 only serializes options already in the list.
        if widget.proto.accept_new_options and widget.value and widget.value not in widget.options:
            return WidgetState(id=widget.id, string_value=widget.value)
        return original_widget_state(widget)

    monkeypatch.setattr(Selectbox, '_widget_state', property(widget_state))
    store = RequestStore(f"sqlite:///{tmp_path / 'entry.db'}")
    prior_month = dt.date.today().replace(day=1) - dt.timedelta(days=1)
    if prior_month.year < 2026:
        pytest.skip('No prior operational month exists yet.')
    store.create({'trip_date': prior_month, 'vehicle_number': 'MH01AA0001',
                  'from_location': 'Pune', 'to_location': 'Wada'})
    app = AppTest.from_file('app.py', default_timeout=20)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Nitish'
    app.run()
    app.selectbox(key='trip_0_company_name').select('Empty Vehicle').run()
    app.date_input(key='trip_0_date').set_value(prior_month)
    app.text_input(key='trip_0_vehicle_number').set_value('MH01AA1234')
    app.selectbox(key='trip_0_from_location').select('Talegaon')
    app.selectbox(key='trip_0_to_location').set_value('New Warehouse Gate 6')
    app.run()
    app.button(key='trip_0_save').click().run()
    assert len(store.list()) == 1
    app.button(key='confirm_outside_month_yes').click().run()
    assert not app.exception
    rows = store.list()
    assert len(rows) == 2
    saved = next(row for row in rows if row['created_by'] == 'Nitish')
    assert saved['trip_date'] == prior_month
    assert saved['to_location'] == 'New Warehouse Gate 6'
    assert saved['from_location'] == 'Talegaon'
    assert 'New Warehouse Gate 6' in app.selectbox(key='trip_1_to_location').options
    assert app.selectbox(key='trip_1_from_location').options == ['Talegaon','Shirwal','Pirangut','Wadki']
