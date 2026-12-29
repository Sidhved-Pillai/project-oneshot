"""Regressions for coherent banking memory in New Entry."""
import ast
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from src.business_memory import build_business_memory, recall


def row(i, transporter='Sample Transport', name='Sample Payee', account='', ifsc='', user='Ajit'):
    return dict(id=i, status='Verified', report_scope='Both', transporter_name=transporter,
                beneficiary_name=name, created_by=user, updated_at=f'2026-12-{i:02d}',
                rtgs_data={'BENE_ACC_NO': account, 'BENE_IFSC': ifsc})


def values(profile):
    return tuple(profile[k][0] for k in ('beneficiary_name', 'account_number', 'ifsc'))


@pytest.mark.parametrize('partial', [('', ''), ('000001', ''), ('', 'TEST0000001')])
def test_later_incomplete_trip_keeps_compatible_complete_bank_snapshot(partial):
    memory = build_business_memory([row(2, account=partial[0], ifsc=partial[1]),
                                    row(1, account='000001', ifsc='TEST0000001')])
    assert values(recall(memory, 'transporters', 'Sample Transport')) == ('Sample Payee','000001','TEST0000001')
    assert values(recall(memory, 'transporter_beneficiaries', 'Sample Transport')['SAMPLEPAYEE']) == ('Sample Payee','000001','TEST0000001')


@pytest.mark.parametrize('latest', [
    row(3, name='Different Payee'),
    row(3, account='999999'),
    row(3, name='Sample-Payee'),
])
def test_never_take_an_incompatible_or_other_payee_bank_snapshot(latest):
    memory = build_business_memory([latest, row(1,account='000001',ifsc='TEST0000001')])
    assert values(recall(memory,'transporters','Sample Transport'))[1:] == (latest['rtgs_data']['BENE_ACC_NO'], '')


def test_blank_import_retains_only_unambiguous_named_snapshot():
    old = row(1, account='000001', ifsc='TEST0000001')
    blank = row(3,name='')
    assert values(recall(build_business_memory([blank,old]),'transporters','Sample Transport')) == ('Sample Payee','000001','TEST0000001')
    different = row(2, name='Other Payee')
    assert values(recall(build_business_memory([blank,different,old]),'transporters','Sample Transport')) == ('','','')
    incompatible = row(2, account='999999')
    assert values(recall(build_business_memory([blank,incompatible,old]),'transporters','Sample Transport')) == ('','','')


def test_conflicting_historical_accounts_are_not_guessed():
    old = row(1, account='000001', ifsc='TEST0000001')
    second = row(2, account='000002', ifsc='TEST0000002')
    memory = build_business_memory([row(3), second, old])
    assert values(recall(memory, 'transporters','Sample Transport')) == ('Sample Payee','','')
    # An explicitly saved complete new profile remains authoritative.
    memory = build_business_memory([second, old])
    assert values(recall(memory, 'transporters','Sample Transport')) == ('Sample Payee','000002','TEST0000002')


@pytest.mark.parametrize('user', ['Ajit','Nitish'])
def test_new_entry_transporter_dropdown_populates_coherent_bank_profile(user):
    tree=ast.parse(Path('app.py').read_text())
    names={'clean_text','apply_saved_beneficiary_profile','beneficiary_selector','apply_saved_transporter_profile','transporter_selector'}
    functions='\n'.join(ast.unparse(n) for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names)
    rows=[row(2),row(1,account='000001',ifsc='TEST0000001'),
          row(3,transporter='Other Transport',name='Other Payee',account='000002',ifsc='TEST0000002'),
          row(4,transporter='Unknown Transport',name='Unknown Payee')]
    source=f'''
import streamlit as st
import pandas as pd
import re
from src.business_memory_v4 import build_business_memory, recall
from src.transporter_profiles import canonical_transporter_name
business_memory = build_business_memory({rows!r})
{functions}
transporter = transporter_selector('test', st, business_memory, {user!r})
beneficiary_selector('test', st, business_memory, transporter)
st.text_input('Account', key='test_beneficiary_account_number')
st.text_input('IFSC', key='test_beneficiary_ifsc_code')
'''
    app=AppTest.from_string(source).run()
    for name, expected in [('Sample Transport',('Sample Payee','000001','TEST0000001')),
                           ('Other Transport',('Other Payee','000002','TEST0000002')),
                           ('Unknown Transport',('Unknown Payee','','')),
                           ('',('','',''))]:
        app.selectbox[0].select(name).run()
        assert not app.exception
        assert (app.selectbox[1].value,app.text_input[0].value,app.text_input[1].value)==expected
