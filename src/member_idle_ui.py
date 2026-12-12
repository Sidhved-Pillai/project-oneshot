"""Enforce session expiry before Streamlit runs callbacks or fragment actions."""

import streamlit as st
import streamlit.components.v1 as components
from streamlit.runtime.scriptrunner import get_script_run_ctx

from .member_sessions_v2 import member_session_active, revoke_member_session

TOKEN_KEY = '_oneshot_member_token'
ACTIVITY_KEY = 'oneshot_idle_activity'

ACTIVITY_BRIDGE = """
<script>
(() => {
  const host = window.parent, doc = host.document;
  host.__oneshotIdleGuard?.abort();
  const guard = new host.AbortController();
  host.__oneshotIdleGuard = guard;
  let lastSent = 0, timer;
  function send() {
    timer = undefined;
    const activity = doc.querySelector('.st-key-oneshot_idle_activity button');
    if (guard.signal.aborted || doc.hidden || !activity) return;
    lastSent = Date.now();
    activity.click();
  }
  function record(event) {
    if (!event.isTrusted || doc.hidden) return;
    if (timer !== undefined) return;
    const wait = Math.max(250, 5000 - (Date.now() - lastSent));
    timer = host.setTimeout(send, wait);
  }
  for (const type of ['pointerdown', 'keydown', 'input', 'click', 'wheel']) {
    doc.addEventListener(type, record, {capture: true, passive: true, signal: guard.signal});
  }
  guard.signal.addEventListener('abort', () => host.clearTimeout(timer), {once: true});
})();
</script>
"""


def end_member_session(*, inactive=False):
    revoke_member_session(st.session_state.get(TOKEN_KEY) or st.query_params.get('member_session'))
    st.query_params.pop('member_session', None)
    st.query_params.pop('ashok_session', None)
    st.session_state.clear()
    if inactive:
        st.session_state['_idle_signed_out'] = True
    else:
        st.session_state['_entry_draft_discard'] = True


def _require_live_session(*, activity=False):
    token = st.session_state.get(TOKEN_KEY)
    if token and not member_session_active(token, activity=activity):
        end_member_session(inactive=True)
        st.rerun()


def install_member_idle_guard():
    ctx = get_script_run_ctx()
    if ctx is None:
        return
    # Streamlit 1.50 runs widget callbacks before the script body. Attach to
    # this session's persistent state so expired widgets cannot run callbacks.
    state = ctx.session_state._state
    if getattr(state, '_oneshot_idle_guard_installed', False):
        return
    dispatch = state.on_script_will_rerun

    def guarded_dispatch(widget_states):
        _require_live_session()
        return dispatch(widget_states)

    state.on_script_will_rerun = guarded_dispatch
    state._oneshot_idle_guard_installed = True


@st.fragment(run_every=15)
def check_member_idle():
    _require_live_session()
    if st.button('Record session activity', key=ACTIVITY_KEY):
        _require_live_session(activity=True)


def watch_member_idle():
    install_member_idle_guard()
    st.markdown('<style>.st-key-oneshot_idle_activity{display:none!important}</style>',
                unsafe_allow_html=True)
    components.html(ACTIVITY_BRIDGE, height=0)
    check_member_idle()
