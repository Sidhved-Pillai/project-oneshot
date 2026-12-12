from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import OperationalError, TimeoutError

from src import app_database


def test_supavisor_session_secret_uses_bounded_transaction_pool(monkeypatch):
    url = app_database.app_database_url(
        'postgres://postgres.tenant:p%40ss@aws-0-example.pooler.supabase.com:5432/postgres'
        '?sslmode=require&options=-c%20statement_timeout%3D30000'
    )
    assert (url.drivername, url.port, url.password) == ('postgresql+psycopg', 6543, 'p@ss')
    assert url.query == {'sslmode': 'require'}
    engine = Mock()
    create = Mock(return_value=engine)
    listen = Mock()
    app_database.app_database_engine.clear()
    monkeypatch.setattr(app_database, 'create_engine', create)
    monkeypatch.setattr(app_database.event, 'listen', listen)

    assert app_database.app_database_engine(url) is engine
    assert app_database.app_database_engine(url) is engine
    create.assert_called_once()
    options = create.call_args.kwargs
    assert options['pool_size'] == 3 and options['max_overflow'] == 0
    assert options['connect_args']['prepare_threshold'] is None
    assert 'options' not in options['connect_args']
    listen.assert_called_once_with(engine, 'begin', app_database._set_transaction_limits)
    connection = Mock()
    listen.call_args.args[-1](connection)
    assert connection.exec_driver_sql.call_args.args[0].count(', true)') == 2
    app_database.app_database_engine.clear()


@pytest.mark.parametrize('url', [
    'postgresql://postgres:password@db.example.supabase.co:5432/postgres',
    'postgresql://postgres:password@postgres.example.com:5432/postgres',
    'sqlite:///local.db',
])
def test_regular_database_endpoint_is_preserved(url):
    parsed = app_database.app_database_url(url)
    assert app_database.app_database_url(parsed) == parsed
    assert parsed.port == (None if url.startswith('sqlite') else 5432)


def test_transient_connection_and_read_exhaustion_are_retried(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(app_database.time, 'sleep', sleep)
    snapshot = Mock(side_effect=[TimeoutError('pool busy'), ('rows', {}, {}, [])])
    store = SimpleNamespace(dashboard_snapshot=snapshot, custom_company_names=lambda: ['Company'])
    get_store = Mock(side_effect=[OperationalError(None, None, Exception('EMAXCONNSESSION')), store, store])

    assert app_database.load_database_snapshot(
        get_store, None, 48, include_payments=True, include_logs=False,
    ) == (store, ('rows', {}, {}, []), ['Company'])
    assert get_store.call_count == 3
    assert [call.args for call in sleep.call_args_list] == [(0.25,), (0.5,)]


def test_bad_configuration_is_not_retried_or_exposed(monkeypatch, caplog):
    sleep = Mock()
    monkeypatch.setattr(app_database.time, 'sleep', sleep)
    error = OperationalError(None, None, SimpleNamespace(sqlstate='28P01', host='internal.endpoint'))
    get_store = Mock(side_effect=error)
    with pytest.raises(OperationalError):
        app_database.load_database_snapshot(get_store, None, 48, include_payments=False, include_logs=False)
    app_database.log_database_startup_failure(error)
    assert '28P01' in caplog.text
    assert 'internal.endpoint' not in caplog.text
    sleep.assert_not_called()
