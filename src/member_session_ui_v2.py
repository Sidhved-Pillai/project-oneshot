"""Enforce session expiry before Streamlit runs callbacks or fragment actions."""

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

from sqlalchemy.exc import SQLAlchemyError

from .app_database import log_database_startup_failure
from .member_sessions_v2 import member_session_active, revoke_member_session

TOKEN_KEY = '_oneshot_member_token'


def session_database_unavailable(exc):
    log_database_startup_failure(exc)
    st.error("Oneshot couldn’t check your session. Please try again shortly.")
    st.button("Retry connection", key="retry_session_connection")
    st.stop()


def end_member_session(*, expired=False, registry=None):
    token = st.session_state.get(TOKEN_KEY) or st.query_params.get('member_session')
    if registry and not expired:
        registry.revoke(token)
    revoke_member_session(token)
    st.query_params.pop('member_session', None)
    st.query_params.pop('ashok_session', None)
    st.session_state.clear()
    if expired:
        st.session_state['_session_expired'] = True
    else:
        st.session_state['_entry_draft_discard'] = True


def _require_live_session(registry=None, codes=None):
    token = st.session_state.get(TOKEN_KEY)
    if not token:
        return
    try:
        active = registry.restore(token, codes) if registry and token.startswith("v2.") else member_session_active(token)
    except SQLAlchemyError as exc:
        session_database_unavailable(exc)
    if not active:
        end_member_session(expired=True)
        st.rerun()


def install_member_session_guard(registry=None, codes=None):
    ctx = get_script_run_ctx()
    if ctx is None:
        return
    # Streamlit 1.50 runs widget callbacks before the script body. Attach to
    # this session's persistent state so expired widgets cannot run callbacks.
    state = ctx.session_state._state
    installed = hasattr(state, '_oneshot_session_validator')
    state._oneshot_session_validator = lambda: _require_live_session(registry, codes)
    if installed:
        return
    # Rebind Streamlit's dispatcher when upgrading a warm session that
    # still has the earlier process-local authentication guard.
    dispatch = type(state).on_script_will_rerun.__get__(state)

    def guarded_dispatch(widget_states):
        state._oneshot_session_validator()
        return dispatch(widget_states)

    state.on_script_will_rerun = guarded_dispatch
