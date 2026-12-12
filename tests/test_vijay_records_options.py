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
    assert "current_user in {'Manish', 'Vijay'}" in source
    assert "'Download Excel'" in source


def test_vijay_new_entry_opens_the_trip_form(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv('DATABASE_URL', f"sqlite:///{tmp_path / 'vijay.db'}")
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    app = AppTest.from_file('app.py', default_timeout=30)
    app.session_state['authenticated'] = True
    app.session_state['authenticated_user'] = 'Vijay'
    app.run()

    assert not app.exception
    new_entry = next(tab for tab in app.tabs if tab.label == 'New Entry')
    assert new_entry.text_input(key='trip_0_invoice_number').label == 'Invoice number *'
    assert new_entry.text_input(key='trip_0_vehicle_number').label == 'Vehicle number *'
    assert new_entry.button(key='trip_0_save').label == 'Save and Add Another'
