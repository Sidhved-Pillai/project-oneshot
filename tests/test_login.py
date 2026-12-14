"""Exercise the real login form without starting database/report services."""

import ast
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


def login_app():
    tree = ast.parse(Path("app.py").read_text())
    constants = {"SPECIAL_CODE_SALT", "SPECIAL_CODE_HASH", "MEMBER_CODE_HASHES", "SPECIAL_MEMBERS"}
    functions = {"clean_text", "verify_special_access_code", "identify_member", "require_authentication", "logout"}
    selected = [node for node in tree.body if
        (isinstance(node, ast.FunctionDef) and node.name in functions) or
        (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in node.targets))]
    source = """
import streamlit as st
import pandas as pd
import hashlib, hmac
from src.member_sessions_v2 import signing_key, issue_member_session, restore_member_session, member_session_active
from src.member_session_ui import TOKEN_KEY, end_member_session, install_member_session_guard
secret = lambda name: None
""" + "\n".join(ast.unparse(node) for node in selected) + """
# Synthetic member code exercises the existing five-digit login path.
MEMBER_CODE_HASHES['Nitish'] = hashlib.pbkdf2_hmac('sha256', b'54321', SPECIAL_CODE_SALT, 600_000).hex()
require_authentication()
install_member_session_guard()
st.success('Authenticated: ' + st.session_state['authenticated_user'])
st.button('Logout', on_click=logout)
def record_action():
    st.session_state['recorded_action'] = True
st.button('Record action', on_click=record_action)
"""
    return AppTest.from_string(source).run()


@pytest.mark.parametrize("code,member", [("1011", "Shyam"), ("54321", "Nitish")])
def test_login_form_accepts_authorized_four_and_five_digit_codes(code, member):
    app = login_app()
    app.text_input[0].set_value(code)
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state["authenticated_user"] == member
    assert app.success[0].value == "Authenticated: " + member
    token = app.query_params['member_session']
    refreshed = login_app()
    refreshed.query_params['member_session'] = token
    refreshed.run()
    assert not refreshed.exception
    assert refreshed.session_state['authenticated_user'] == member
    assert refreshed.session_state['is_special_member'] == (member == 'Shyam')


@pytest.mark.parametrize("code", ["101", "0000", "abcd", "1234567"])
def test_login_rejects_unknown_or_invalid_codes(code):
    app = login_app()
    app.text_input[0].set_value(code)
    app.button[0].click().run()
    assert not app.exception
    assert app.error[0].value == "Incorrect access code. Please try again."


def test_logout_clears_authentication_drafts_and_reconnect_tokens():
    app = login_app()
    app.text_input[0].set_value('1011')
    app.button[0].click().run()
    app.session_state['shyam_pending_receipts'] = {'REQ-TEST': True}
    app.query_params['ashok_session'] = 'legacy-token'
    next(button for button in app.button if button.label == 'Logout').click().run()
    assert not app.exception
    assert 'authenticated_user' not in app.session_state
    assert 'shyam_pending_receipts' not in app.session_state
    assert 'member_session' not in app.query_params
    assert 'ashok_session' not in app.query_params
    assert app.text_input[0].label == 'Enter the member access code to continue'


def test_expired_session_is_rejected_before_app_callbacks(monkeypatch):
    from src import member_sessions

    clock = [10000]
    monkeypatch.setattr(member_sessions, '_now', lambda now: clock[0] if now is None else now)
    app = login_app()
    app.text_input[0].set_value('1011')
    app.button[0].click().run()
    token = app.query_params['member_session']
    app.session_state['unsaved_widget_state'] = 'draft'
    clock[0] += member_sessions.SESSION_LIFETIME_SECONDS
    next(button for button in app.button if button.label == 'Record action').click().run()
    assert not app.exception
    assert 'recorded_action' not in app.session_state
    assert 'unsaved_widget_state' not in app.session_state
    assert '_entry_draft_discard' not in app.session_state
    assert 'member_session' not in app.query_params
    assert 'session expired' in app.info[0].value

    reopened = login_app()
    reopened.query_params['member_session'] = token
    reopened.run()
    assert not reopened.exception
    assert reopened.text_input and 'authenticated_user' not in reopened.session_state


def test_idle_time_does_not_expire_sessions_and_logout_revokes_only_one():
    from src.member_sessions import (issue_member_session, member_session_active,
                                     restore_member_session, revoke_member_session)
    key, codes, member = b'test-key', {'Shyam': 'test-hash'}, 'Shyam'
    first = issue_member_session(member, key, codes, now=100)
    second = issue_member_session(member, key, codes, now=100)
    assert first != second
    assert restore_member_session(first, key, codes, now=1300) == member
    assert member_session_active(second, now=3600)
    revoke_member_session(first)
    assert restore_member_session(first, key, codes, now=3601) is None
    assert restore_member_session(second, key, codes, now=3601) == member


def test_logout_handles_a_widget_change_in_the_same_rerun():
    app = login_app()
    app.text_input[0].set_value('1011')
    app.button[0].click().run()
    next(button for button in app.button if button.label == 'Record action').click()
    next(button for button in app.button if button.label == 'Logout').click().run()
    assert not app.exception
    assert 'recorded_action' not in app.session_state
    assert 'authenticated_user' not in app.session_state
    assert 'member_session' not in app.query_params


def test_stale_reconnect_parameter_does_not_discard_a_fresh_login():
    app = login_app()
    app.query_params["member_session"] = "stale-token"
    app.text_input[0].set_value("54321")
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state["authenticated_user"] == "Nitish"
    assert app.query_params["member_session"] != "stale-token"


def test_live_sessions_survive_module_reload_but_logout_still_revokes():
    from importlib import reload
    from src import member_sessions

    key, codes = b"test-key", {"Nitish": "test-hash"}
    token = member_sessions.issue_member_session("Nitish", key, codes)
    reload(member_sessions)
    assert member_sessions.restore_member_session(token, key, codes) == "Nitish"
    member_sessions.revoke_member_session(token)
    assert member_sessions.restore_member_session(token, key, codes) is None
