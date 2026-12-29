"""Fresh PostgreSQL row snapshots without repeatedly transferring unchanged metadata.

Each read still observes database row versions. PostgreSQL xmin changes on any
UPDATE, including writes from other apps, even without updated_at changes.
"""
from sqlalchemy import literal_column, select

from .request_store import REQUEST_METADATA_COLUMNS, requests


class VersionedTripSnapshot:
    # A single bounded immutable-by-convention cache, shared by the store.
    # Concurrent readers take their own snapshot reference; they never mutate it.
    def __init__(self):
        self._cache = None

    @staticmethod
    def _active(query):
        return query.where(requests.c.status != 'Cancelled', requests.c.is_archived.is_(False))

    @staticmethod
    def _ordered(query):
        return query.order_by(requests.c.trip_date.desc(), requests.c.id.desc())

    def _full(self, conn, version):
        raw = conn.execute(self._ordered(self._active(
            select(*REQUEST_METADATA_COLUMNS, version)))).mappings()
        entries = {}
        for row in raw:
            metadata = dict(row)
            token = metadata.pop('_snapshot_xmin')
            entries[metadata['id']] = (token, metadata)
        self._cache = entries
        return [dict(metadata) for _, metadata in entries.values()]

    def read(self, conn):
        # Non-Postgres stores (e.g. SQLite test mode) retain original semantics.
        if conn.dialect.name != 'postgresql':
            return [dict(row) for row in conn.execute(self._ordered(self._active(
                select(*REQUEST_METADATA_COLUMNS)))).mappings()]
        version = literal_column('xmin::text').label('_snapshot_xmin')
        previous = self._cache
        if previous is None:
            return self._full(conn, version)

        # The manifest defines the snapshot's row order and exact row versions.
        manifest = list(conn.execute(self._ordered(self._active(
            select(requests.c.id, version)))))
        changed = [row_id for row_id, token in manifest
                   if row_id not in previous or previous[row_id][0] != token]
        # A large import/restore is more efficient as one full read.
        if len(changed) > max(256, len(manifest) // 4):
            return self._full(conn, version)
        fresh = {}
        if changed:
            rows = conn.execute(self._active(select(*REQUEST_METADATA_COLUMNS, version))
                                .where(requests.c.id.in_(changed))).mappings()
            for row in rows:
                metadata = dict(row)
                token = metadata.pop('_snapshot_xmin')
                fresh[metadata['id']] = (token, metadata)
        entries = {}
        for row_id, token in manifest:
            entry = fresh.get(row_id, previous.get(row_id))
            if entry is None or entry[0] != token:
                # A row changed between manifest and fetch. Never stitch
                # inconsistent generations; read one fresh full statement.
                return self._full(conn, version)
            entries[row_id] = entry
        self._cache = entries
        # Callers can enrich and edit their own row dictionaries without
        # corrupting another session's cache. DTR/RTGS metadata are text columns.
        return [dict(metadata) for _, metadata in entries.values()]
