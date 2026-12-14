"""Enforce session expiry before Streamlit runs callbacks or fragment actions."""

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

from .member_sessions_v2 import member_session_active, revoke_member_session

TOKEN_KEY = '_oneshot_member_token'


def end_member_session(*, expired=False):
    revoke_member_session(st.session_state.get(TOKEN_KEY) or st.query_params.get('member_session'))
    st.query_params.pop('member_session', None)
    st.query_params.pop('ashok_session', None)
    st.session_state.clear()
    if expired:
        st.session_state['_session_expired'] = True
    else:
        st.session_state['_entry_draft_discard'] = True


def _require_live_session():
    token = st.session_state.get(TOKEN_KEY)
    if token and not member_session_active(token):
        end_member_session(expired=True)
        st.rerun()


def install_member_session_guard():
    ctx = get_script_run_ctx()
    if ctx is None:
        return
    # Streamlit 1.50 runs widget callbacks before the script body. Attach to
    # this session's persistent state so expired widgets cannot run callbacks.
    state = ctx.session_state._state
    if getattr(state, '_oneshot_session_guard_installed', False):
        return
    dispatch = state.on_script_will_rerun

    def guarded_dispatch(widget_states):
        _require_live_session()
        return dispatch(widget_states)

    state.on_script_will_rerun = guarded_dispatch
    state._oneshot_session_guard_installed = True
