"""Persist reconnect credentials in the same database as the workspace."""

import hashlib
import hmac
import secrets
import time

import streamlit as st
from sqlalchemy import Column, Integer, MetaData, String, Table, delete, insert, select, text

from .app_database import app_database_engine, app_database_url
from .member_sessions import SESSION_LIFETIME_SECONDS

_sessions = Table(
    "oneshot_member_sessions", MetaData(),
    Column("token_hash", String(64), primary_key=True),
    Column("member", String(120), nullable=False),
    Column("code_hash", String(64), nullable=False),
    Column("expires_at", Integer, nullable=False, index=True),
)


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class MemberSessionStore:
    def __init__(self, engine):
        self.engine = engine
        with engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('oneshot-member-sessions-schema'))"))
            _sessions.create(conn, checkfirst=True)

    def issue(self, member, codes):
        now = int(time.time())
        token = "v2." + secrets.token_urlsafe(32)
        with self.engine.begin() as conn:
            conn.execute(delete(_sessions).where(_sessions.c.expires_at <= now))
            conn.execute(insert(_sessions).values(
                token_hash=_digest(token), member=member, code_hash=_digest(codes[member]),
                expires_at=now + SESSION_LIFETIME_SECONDS,
            ))
        return token

    def restore(self, token, codes):
        if not isinstance(token, str) or len(token) != 46 or not token.startswith("v2."):
            return None
        with self.engine.connect() as conn:
            row = conn.execute(select(_sessions.c.member, _sessions.c.code_hash).where(
                _sessions.c.token_hash == _digest(token), _sessions.c.expires_at > int(time.time()),
            )).one_or_none()
        if row and row.member in codes and hmac.compare_digest(row.code_hash, _digest(codes[row.member])):
            return row.member
        return None

    def revoke(self, token):
        if isinstance(token, str) and token.startswith("v2."):
            with self.engine.begin() as conn:
                conn.execute(delete(_sessions).where(_sessions.c.token_hash == _digest(token)))


@st.cache_resource(show_spinner=False)
def get_member_session_store(url):
    return MemberSessionStore(app_database_engine(app_database_url(url)))
