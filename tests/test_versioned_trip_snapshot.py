"""Version manifest correctness and race fallback without production data."""
from types import SimpleNamespace
from sqlalchemy.dialects import postgresql
from src.versioned_snapshot import VersionedTripSnapshot


class Result(list):
    def mappings(self):
        return self


class FakePostgres:
    dialect = SimpleNamespace(name='postgresql')

    def __init__(self):
        self.rows = {1: ('10', 'first'), 2: ('11', 'second')}
        self.calls = []
        self.after_manifest = None

    def execute(self, query):
        statement = str(query.compile(dialect=postgresql.dialect()))
        assert 'xmin::text' in statement
        assert 'source_image' not in statement
        assert 'is_archived' in statement and 'status' in statement
        cols = [col.key for col in query.selected_columns]
        if cols == ['id', '_snapshot_xmin']:
            self.calls.append('manifest')
            result = Result([(i, self.rows[i][0]) for i in sorted(self.rows, reverse=True)])
            if self.after_manifest:
                callback, self.after_manifest = self.after_manifest, None
                callback()
            return result
        params = query.compile(dialect=postgresql.dialect()).params
        ids = next((v for v in params.values() if isinstance(v, list)), None)
        self.calls.append('delta' if ids is not None else 'full')
        return Result([{'id': i, 'beneficiary_name': self.rows[i][1], '_snapshot_xmin': self.rows[i][0]}
                       for i in sorted(self.rows, reverse=True) if ids is None or i in ids])


def test_unchanged_rows_do_not_transfer_full_metadata_and_callers_cannot_mutate_cache():
    cache, conn = VersionedTripSnapshot(), FakePostgres()
    result = cache.read(conn)
    assert conn.calls == ['full']
    result[0]['beneficiary_name'] = 'changed in screen'
    assert cache.read(conn)[0]['beneficiary_name'] == 'second'
    assert conn.calls == ['full', 'manifest']


def test_changes_new_rows_removed_rows_and_order_follow_current_manifest():
    cache, conn = VersionedTripSnapshot(), FakePostgres()
    cache.read(conn)
    conn.rows = {2: ('12', 'edited'), 3: ('13', 'new')}
    result = cache.read(conn)
    assert result == [{'id': 3, 'beneficiary_name': 'new'}, {'id': 2, 'beneficiary_name': 'edited'}]
    assert conn.calls == ['full', 'manifest', 'delta']


def test_concurrent_change_during_fetch_falls_back_to_full_read():
    cache, conn = VersionedTripSnapshot(), FakePostgres()
    cache.read(conn)
    conn.rows[2] = ('12', 'edited')
    conn.after_manifest = lambda: conn.rows.update({2: ('13', 'changed again')})
    assert cache.read(conn)[0]['beneficiary_name'] == 'changed again'
    assert conn.calls == ['full', 'manifest', 'delta', 'full']


def test_large_refresh_uses_full_read():
    cache, conn = VersionedTripSnapshot(), FakePostgres()
    cache.read(conn)
    conn.rows.update({i: ('13', 'new') for i in range(3, 400)})
    assert len(cache.read(conn)) == 399
    assert conn.calls == ['full', 'manifest', 'full']
