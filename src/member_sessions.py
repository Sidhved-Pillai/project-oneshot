"""Signed, expiring reconnect tokens bound to a member and their current code."""
import base64
import hashlib
import hmac
import os
import secrets
from threading import Lock
import time

import streamlit as st


@st.cache_resource
def signing_key(configured):
    # Never derive a signing key from publicly visible code hashes.
    return configured.encode() if configured else os.urandom(32)


IDLE_TIMEOUT_SECONDS = 20 * 60
SESSION_LIFETIME_SECONDS = 7 * 24 * 60 * 60
_sessions = {}
_lock = Lock()


def _now(now):
    return time.time() if now is None else now


def _session_deadline(record):
    last_activity, absolute_expiry = record
    return min(last_activity + IDLE_TIMEOUT_SECONDS, absolute_expiry)


def issue_member_session(member, key, codes, now=None):
    now = _now(now)
    expires = int(now) + SESSION_LIFETIME_SECONDS
    payload = f"{member}|{expires}|{secrets.token_urlsafe(24)}".encode()
    encoded = base64.urlsafe_b64encode(payload).decode().rstrip('=')
    bound_key = hmac.new(key, codes[member].encode(), hashlib.sha256).digest()
    signature = hmac.new(bound_key, encoded.encode(), hashlib.sha256).hexdigest()
    token = f'{encoded}.{signature}'
    with _lock:
        for existing, record in list(_sessions.items()):
            if _session_deadline(record) <= now:
                del _sessions[existing]
        _sessions[token] = (now, expires)
    return token


def member_session_active(token, *, activity=False, now=None):
    """Check a server-issued session before optionally extending its idle deadline."""
    now = _now(now)
    with _lock:
        record = _sessions.get(token)
        if record is None:
            return False
        if _session_deadline(record) <= now:
            del _sessions[token]
            return False
        if activity:
            _sessions[token] = (max(now, record[0]), record[1])
        return True


def revoke_member_session(token):
    with _lock:
        _sessions.pop(token, None)


def restore_member_session(token, key, codes, now=None):
    if not isinstance(token, str) or not token:
        return None
    try:
        encoded, supplied = token.split('.', 1)
        member, expiry, _ = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)).decode().split('|', 2)
        if member not in codes or int(expiry) <= _now(now):
            return None
        bound_key = hmac.new(key, codes[member].encode(), hashlib.sha256).digest()
        expected = hmac.new(bound_key, encoded.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, supplied) and member_session_active(token, now=now):
            return member
        return None
    except (ValueError, TypeError, UnicodeError):
        return None
