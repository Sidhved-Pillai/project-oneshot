"""Keep the web app's database connections bounded across Streamlit reruns."""

import logging
import time

import streamlit as st
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, TimeoutError

LOGGER = logging.getLogger(__name__)


def app_database_url(url):
    parsed = make_url(url)
    if parsed.drivername in {'postgres', 'postgresql'}:
        parsed = parsed.set(drivername='postgresql+psycopg')
    if (parsed.drivername == 'postgresql+psycopg'
            and (parsed.host or '').lower().endswith('.pooler.supabase.com')
            and parsed.port in (None, 5432, 6543)):
        # Supavisor's transaction endpoint releases the backend after each transaction.
        parsed = parsed.set(port=6543).difference_update_query(['options'])
    return parsed


def _set_transaction_limits(conn):
    conn.exec_driver_sql(
        "SELECT set_config('statement_timeout', '30s', true), set_config('lock_timeout', '5s', true)"
    )


@st.cache_resource(show_spinner=False)
def app_database_engine(url):
    if url.get_backend_name() == 'sqlite':
        return create_engine(url, pool_pre_ping=True, connect_args={'check_same_thread': False})

    connect_args = {'connect_timeout': 5, 'application_name': 'project-oneshot-streamlit'}
    transaction_pooler = (url.drivername == 'postgresql+psycopg'
                          and (url.host or '').lower().endswith('.pooler.supabase.com')
                          and url.port == 6543)
    if transaction_pooler:
        connect_args['prepare_threshold'] = None
    else:
        connect_args['options'] = '-c statement_timeout=30000 -c lock_timeout=5000'
    engine = create_engine(
        url, pool_size=3, max_overflow=0, pool_timeout=5, pool_recycle=300,
        pool_pre_ping=True, connect_args=connect_args,
    )
    if transaction_pooler:
        event.listen(engine, 'begin', _set_transaction_limits)
    return engine


def load_database_snapshot(get_store, url, version, *, include_payments, include_logs):
    """Retry transient startup or read failures before returning control to the user."""
    for attempt in range(3):
        try:
            store = get_store(url, version)
            if hasattr(store, 'app_snapshot'):
                snapshot, companies = store.app_snapshot(include_payments=include_payments, include_logs=include_logs)
            else:
                snapshot = store.dashboard_snapshot(include_payments=include_payments, include_logs=include_logs)
                companies = store.custom_company_names()
            return store, snapshot, companies
        except (OperationalError, TimeoutError) as exc:
            if isinstance(exc, OperationalError):
                state = getattr(exc.orig, 'sqlstate', None)
                if state and not (state.startswith('08') or state in {'53300', '57P03'}):
                    raise
            if attempt == 2:
                raise
            time.sleep(0.25 * (attempt + 1))


def log_database_startup_failure(exc):
    # Driver exception text can expose the database endpoint and connection details.
    LOGGER.error('Oneshot database startup failed (%s, SQLSTATE %s)',
                 type(exc).__name__, getattr(getattr(exc, 'orig', None), 'sqlstate', None))
