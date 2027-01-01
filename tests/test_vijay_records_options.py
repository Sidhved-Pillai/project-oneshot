import ast
from pathlib import Path


def test_vijay_bulk_import_and_pending_matching_are_removed():
    tree = ast.parse(Path('app.py').read_text())
    labels = {node.args[0].value for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == 'expander' and node.args
              and isinstance(node.args[0], ast.Constant)}
    assert 'Import Excel' not in labels
    assert 'Upload Pending Invoices & Match' not in labels
    source = ast.unparse(tree)
    assert 'vijay_pending_invoice_uploads' not in source
    assert 'confirm_vijay_records_import' not in source
    assert "'Download Excel'" in source


def test_vijay_new_entry_only_offers_invoice_upload(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{tmp_path / 'vijay.db'}")
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    app = AppTest.from_file('app.py', default_timeout=30)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Vijay'
    app.run()

    assert not app.exception
    assert [tab.label for tab in app.tabs] == ['New Entry', 'Additional Payment', 'Records']
    assert not any(panel.label == "Match LR" for panel in app.tabs[1].expander)
    new_entry = app.tabs[0]
    invoice, = new_entry.get('file_uploader')
    assert invoice.proto.label == 'Upload Bisleri Invoices'
    assert set(invoice.proto.type) == {'.pdf', '.jpg', '.jpeg', '.png'}
    assert all(item.label != 'Upload Existing Workbook' for item in new_entry.expander)


def test_removed_vijay_filter_values_no_longer_restrict_results():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string("""
import datetime as dt
import streamlit as st
from src.batched_records import render_filters

st.session_state.setdefault('applied_records_filters_Vijay', {
    'branch':'Pune', 'company':'Old name', 'placer':'Vijay', 'ownership':'Outside',
})
st.session_state['result'] = render_filters([], 'Vijay', dt.date(2026, 12, 24))
""").run()
    assert not app.exception
    assert not {'Branch', 'Company Name', 'Vehicle placed by', 'Own or outside'} & {widget.label for widget in app.selectbox}
    result = app.session_state['result']
    assert (result['branch'], result['company'], result['placer'], result['ownership']) == ('All', 'All', 'All', 'Both')
