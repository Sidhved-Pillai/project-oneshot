"""Load inactivity-aware sessions on a warm deployment."""
from importlib import reload

from . import member_sessions

_sessions = reload(member_sessions)
signing_key = _sessions.signing_key
issue_member_session = _sessions.issue_member_session
restore_member_session = _sessions.restore_member_session
member_session_active = _sessions.member_session_active
revoke_member_session = _sessions.revoke_member_session
