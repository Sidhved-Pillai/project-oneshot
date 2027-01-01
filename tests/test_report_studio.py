"""Exercise the production report renderer without login/network setup."""
import ast
import datetime as dt
import json
from pathlib import Path
from streamlit.testing.v1 import AppTest
from tests.test_report_filters import run


def report_source(db_path, user='Sid'):
    tree=ast.parse(Path('app.py').read_text())
    modules={'src.expense_linking','src.invoice_display','src.number_format','src.expense_periods',
        'src.trip_dtr_report_v5','src.rtgs_report_v3','src.historical_dtr_batch','src.text_normalization_v3','src.transporter_profiles',
        'src.vehicle_normalization','src.vehicle_placer','src.current_pnl_report_v10','src.report_filters_v6','src.report_status','src.report_filters','src.report_grid_v2','src.report_design','src.report_status',
        'src.billtee_payments','src.upi_payments','src.balance_reconciliation','src.balance_payments',
        'src.row_cache_digest','src.report_scroll','src.dtr_dates','src.ashok_dates','src.vijay_finance_v2','src.historical_pnl','src.pnl_excel'}
    helpers={'scope_report_rows','clean_text','number','as_date','unpack','ownership_matches','request_label',
        'rtgs_row_styles','rtgs_remark','trip_auto_remark','dtr_cell_value','changed_dtr_rows',
        'cached_report_dtr_frame','cached_dtr_excel','cached_rtgs_excel','cached_pnl_excel','render_generate_reports'}
    nodes=[n for n in tree.body if isinstance(n,ast.ImportFrom) and n.module in modules or isinstance(n,ast.FunctionDef) and n.name in helpers]
    prefix=f'''
import datetime as dt
from contextlib import nullcontext
from functools import partial
import hashlib,json,re
from numbers import Number
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from src import current_pnl_report_v10 as pnl_reporting
from src.request_store import RequestStore
from src.rtgs_preview import preview_rtgs_report
from tests.test_pending_payments import trip
from src.operational_dates import OPERATIONS_START
current_user={user!r}
can_generate_reports=can_generate_pnl=True
KNOWN_COMPANIES=[]
CUSTOM_COMPANIES=[]
KNOWN_LOCATIONS=[]
secret=lambda name:None
page_intro=lambda *args:None
workflow_steps=lambda *args:None
audit_action=lambda *args:None
complete_rtgs_download=lambda *args:None
'''
    setup=f'''
store=RequestStore({'sqlite:///'+str(db_path)!r})
original_read=store.dashboard_snapshot
def counted_read(*args,**kwargs):
    st.session_state['snapshot_reads']=st.session_state.get('snapshot_reads',0)+1
    return original_read(*args,**kwargs)
store.dashboard_snapshot=counted_read
if 'fixture' not in st.session_state:
    trip(store,trip_date=dt.date(2026,11,10),invoice_number='TEST-INV',revenue=3000,rtgs_advance=1000)
    st.session_state['_report_source']=store.dashboard_snapshot()[:3]
    st.session_state['_report_refresh_metadata']=True
    st.session_state['fixture']=True
original_export=cached_rtgs_excel
def capture_export(frame,date):
    st.session_state['rtgs_export_frame']=frame.copy()
    return original_export(frame,date)
cached_rtgs_excel=capture_export
render_report_filters=partial(render_report_filters,today=dt.date(2026,11,30))
render_generate_reports()
'''
    return prefix+ast.unparse(ast.Module(body=nodes,type_ignores=[]))+setup


def apply(app,kind):
    app.get('button_group')[0].set_value([kind])
    app.button(key='apply_report_filters').click()
    run(app)
    assert not app.exception


def test_all_report_formats_keep_working_and_apply_refreshes_saved_entries(tmp_path):
    path=tmp_path/'reports.db'
    app=AppTest.from_string(report_source(path)).run()
    assert not app.exception and app.dataframe
    apply(app,'DTR')
    assert len(app.dataframe[0].value)==1
    assert app.dataframe[0].value.iloc[0]['Invoice No.']=='TEST-INV'
    reads=app.session_state['snapshot_reads']
    app.date_input[0].set_value((dt.date(2026,11,1),dt.date(2026,11,16)))
    run(app)
    assert app.session_state['snapshot_reads']==reads
    assert len(app.dataframe[0].value)==1
    from src.request_store import RequestStore
    from tests.test_pending_payments import trip
    trip(RequestStore('sqlite:///'+str(path)),trip_date=dt.date(2026,11,11),invoice_number='SECOND')
    apply(app,'DTR')
    assert len(app.dataframe[0].value)==2
    apply(app,'RTGS')
    grid=app.session_state['_rtgs_badge_table']['frame']
    assert len(grid)==1
    assert grid.iloc[0]['Amount']==1000
    assert grid.iloc[0]['Invoice No.']=='TEST-INV'
    assert grid.iloc[0]['Account Number']=='001234'
    from src.rtgs_report_v3 import RTGS_REVIEW_COLUMNS
    exported=app.session_state['rtgs_export_frame']
    assert exported.columns.tolist()==[*RTGS_REVIEW_COLUMNS,'_payment_kind','_payment_id']
    assert 'Branch' not in exported.columns
    assert exported.iloc[0]['BENE_ACC_NO']=='001234'
    assert not app.expander
    assert not any('Mark selected' in b.label or 'Mark Selected' in b.label for b in app.button)
    reads=app.session_state['snapshot_reads']
    assert not any(c.label == 'Select all' for c in app.checkbox)
    run(app)
    assert not app.exception and app.session_state['snapshot_reads']==reads
    apply(app,'P&L')
    assert any('<th>Profit</th>' in item.value for item in app.markdown)


def test_rtgs_download_requests_a_fresh_fragment_snapshot():
    from types import SimpleNamespace
    tree=ast.parse(Path('app.py').read_text())
    callback=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='complete_rtgs_download')
    calls=[];state={}
    namespace={'store':SimpleNamespace(mark_rtgs_done=lambda numbers,edited_by:calls.append((numbers,edited_by)) or len(numbers)),
        'st':SimpleNamespace(session_state=state),'current_user':'Nikhat','audit_action':lambda *args:None}
    exec(compile(ast.Module(body=[callback],type_ignores=[]),'callback','exec'),namespace)
    namespace['complete_rtgs_download'](['REQ-1'],dt.date(2026,11,1),dt.date(2026,11,17))
    assert calls==[(['REQ-1'],'Nikhat')] and state['_report_refresh_source'] is True


def test_report_switches_render_immediately_without_reapplying_dates(tmp_path):
    app=AppTest.from_string(report_source(tmp_path/'switch.db')).run()
    app.date_input(key='report_from_v2').set_value(dt.date(2026,11,10))
    app.date_input(key='report_to_v2').set_value(dt.date(2026,11,10))
    apply(app,'DTR')
    for kind,column in [('RTGS','Amount'),('P&L','Profit'),('DTR','Invoice No.')]:
        app.get('button_group')[0].set_value([kind]);run(app)
        assert not app.exception
        if kind == 'P&L':
            assert any('<th>Profit</th>' in item.value for item in app.markdown)
        else:
            frame=app.session_state['_rtgs_badge_table']['frame'] if kind=='RTGS' else app.dataframe[0].value
            assert column in frame.columns
        assert app.session_state['report_applied_filters']['start']==dt.date(2026,11,10)
        assert app.session_state['report_applied_filters']['end']==dt.date(2026,11,10)
    app.date_input(key='report_from_v2').set_value(dt.date(2026,11,11))
    app.date_input(key='report_to_v2').set_value(dt.date(2026,11,12))
    apply(app,'DTR')
    app.get('button_group')[0].set_value(['RTGS']);run(app)
    assert not app.exception
    assert not app.dataframe and app.info


def test_rtgs_return_uses_loaded_snapshot_and_removed_actions_stay_removed(tmp_path):
    app=AppTest.from_string(report_source(tmp_path/'reuse.db')).run()
    apply(app,'RTGS')
    reads=app.session_state['snapshot_reads']
    for kind in ['DTR','RTGS']:
        app.get('button_group')[0].set_value([kind]);run(app)
        assert not app.exception
    assert app.session_state['snapshot_reads']==reads
    assert not app.expander
    assert not any('Mark selected' in button.label or 'Mark Selected' in button.label for button in app.button)


def test_combined_pnl_includes_monthly_actuals_and_live_dates(tmp_path):
    monthly_row = ["Wada", 700, 0, 700, *([0] * 15), 200, 200, 500]
    monthly_actuals = json.dumps({"2026-09": [monthly_row]})
    source = report_source(tmp_path / "pnl.db").replace(
        "secret=lambda name:None", f"secret=lambda name:{monthly_actuals!r}",
    )
    app = AppTest.from_string(source).run()
    app.get("button_group")[0].set_value(["P&L"])
    run(app)
    app.date_input(key="report_from_v2").set_value(dt.date(2026, 9, 1))
    app.date_input(key="report_to_v2").set_value(dt.date(2026, 11, 10))
    apply(app, "P&L")

    assert any("September 2026" in caption.value for caption in app.caption)
    table = next(item.value for item in app.markdown if '<th>Profit</th>' in item.value)
    assert "Wada" in table
    assert "3,700.00" in table


def test_november_andheri_uses_live_entries_on_screen_and_in_excel(tmp_path):
    from io import BytesIO
    from openpyxl import load_workbook

    from src.request_store import RequestStore

    path = tmp_path / "november.db"
    store = RequestStore(f"sqlite:///{path}")
    trip_data = {"created_by": "Vijay", "branch": "Andheri", "trip_date": dt.date(2026, 11, 10),
                 "vehicle_number": "MH04HD4001", "ownership_type": "Own"}
    store.create({**trip_data, "report_scope": "DTR", "revenue": 3879206, "diesel_advance": 1000,
                  "rtgs_advance": 750})
    store.create({**trip_data, "report_scope": "Expense", "amount": 500,
                  "dtr_data": {"categories": {"Repair and maintenance": 500}}})
    from src.historical_pnl import HISTORICAL_COLUMNS

    historical = [
        {"Branch": "Andheri", "Total Revenue": 4_000_000, "Expense": 3_713_668, "Profit": 286_332},
        {"Branch": "Wada", "Total Revenue": 300_000, "Route Expense": 185_300,
         "Expense": 185_300, "Profit": 114_700},
    ]
    configured = json.dumps({"2026-11": [[row.get(column, 0) for column in HISTORICAL_COLUMNS]
                                        for row in historical]})
    source = report_source(path).replace('secret=lambda name:None', f'secret=lambda name:{configured!r}').replace(
        "\nrender_generate_reports()\n",
        """
original_pnl_export = cached_pnl_excel
def capture_pnl_export(*args):
    workbook = original_pnl_export(*args)
    st.session_state['pnl_workbook'] = workbook
    return workbook
cached_pnl_excel = capture_pnl_export
render_generate_reports()""",
    )
    app = AppTest.from_string(source).run()
    app.get("button_group")[0].set_value(["P&L"])
    run(app)
    app.date_input(key="report_from_v2").set_value(dt.date(2026, 11, 1))
    app.date_input(key="report_to_v2").set_value(dt.date(2026, 11, 30))
    apply(app, "P&L")

    table = next(item.value for item in app.markdown if "<th>Profit</th>" in item.value)
    for value in ("Route Expense", "Andheri", "38,79,206.00", "38,77,456.00", "1,85,300.00"):
        assert value in table
    sheet = load_workbook(BytesIO(app.session_state["pnl_workbook"]))["P&L"]
    header, *data = sheet.iter_rows(min_row=3, values_only=True)
    rows = {row[0]: dict(zip(header, row)) for row in data}
    andheri = rows["Andheri"]
    assert andheri["Total Revenue"] == 3_879_206
    assert andheri["Route Expense"] == 750
    assert andheri["Extra Exp"] == 0
    assert andheri["Expense"] == 1750
    assert andheri["R & M"] == 0
    assert andheri["Profit"] == 3_877_456
    assert "UPI" not in header
    assert rows["Wada"]["Route Expense"] == 185_300
    assert rows["Total"]["Total Revenue"] == 4_179_206
    assert rows["Total"]["Profit"] == rows["Total"]["Total Revenue"] - rows["Total"]["Expense"]

    app.date_input(key="report_to_v2").set_value(dt.date(2026, 11, 29))
    apply(app, "P&L")
    assert any("38,79,206.00" in item.value for item in app.markdown)
