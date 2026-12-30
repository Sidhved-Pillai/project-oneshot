import datetime as dt
import json
import math
import os
import uuid
from contextlib import nullcontext
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd
from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Integer, LargeBinary, MetaData, Numeric,
    String, Table, Text, bindparam, case, create_engine, delete, false, func, insert, inspect, literal, select, text, union_all, update,
)

from .config import DATA
from .dtr_generator import DTR_COLUMNS
from .balance_payments import BALANCE_PREFIX, can_send_balance
from .upi_payments import UPI_PREFIX, can_send_upi
from .payment_access import PENDING_PAYMENT_USERS
from .reimbursement_owner import reimbursement_owner
from .record_integrity import expense_summary


metadata = MetaData()
requests = Table(
    "dtr_requests",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("request_number", String(40), unique=True, index=True),
    Column("report_scope", String(20), nullable=False, default="DTR", server_default="DTR", index=True),
    Column("rtgs_data", Text, nullable=False, default="{}", server_default="{}"),
    Column("dtr_data", Text, nullable=False, default="{}", server_default="{}"),
    Column("batch_id", String(40), nullable=True, index=True),
    Column("trip_date", Date, nullable=False, index=True),
    Column("vehicle_number", String(40), nullable=False),
    Column("vehicle_type", String(80), default=""),
    Column("ownership_type", String(40), default=""),
    Column("from_location", String(160), default=""),
    Column("to_location", String(160), default=""),
    Column("company_name", String(200), default=""),
    Column("branch", String(160), default=""),
    Column("invoice_number", String(120), default=""),
    Column("beneficiary_name", String(200), default=""),
    Column("transporter_name", String(200), default=""),
    Column("expense_type", String(80), default=""),
    Column("amount", Numeric(14, 2), default=0),
    Column("payment_mode", String(80), default=""),
    Column("diesel_quantity", Numeric(14, 2), nullable=True),
    Column("revenue", Numeric(14, 2), default=0),
    Column("transporter_freight", Numeric(14, 2), default=0),
    Column("rtgs_advance", Numeric(14, 2), default=0),
    Column("rtgs_later", Boolean, nullable=False, default=False, server_default=false()),
    Column("rtgs_done", Boolean, nullable=False, default=False, server_default=false(), index=True),
    Column("cash_advance", Numeric(14, 2), default=0),
    Column("upi", Numeric(14, 2), default=0),
    Column("diesel_advance", Numeric(14, 2), default=0),
    Column("total_advance", Numeric(14, 2), default=0),
    Column("balance_amount", Numeric(14, 2), default=0),
    Column("payment", Numeric(14, 2), default=0),
    Column("status", String(30), default="Submitted", index=True),
    Column("notes", Text, default=""),
    Column("source_filename", String(255), default=""),
    Column("source_mime_type", String(100), default=""),
    Column("source_image", LargeBinary, nullable=True),
    Column("created_by", String(120), default=""),
    Column("created_at", DateTime, nullable=False, server_default=func.now()),
    Column("updated_at", DateTime, nullable=False, server_default=func.now()),
    Column("is_archived", Boolean, nullable=False, default=False, server_default=false()),
)

TRIP_NOTE_LIMIT = 500
trip_notes = Table(
    "shyam_trip_notes", metadata,
    Column("request_number", String(40), ForeignKey("dtr_requests.request_number", ondelete="CASCADE"), primary_key=True),
    Column("note", Text, nullable=False),
    Column("created_at", DateTime, nullable=False),
)

balance_payments = Table(
    "trip_balance_payments", metadata,
    Column("request_number", String(40), primary_key=True),
    Column("amount", Numeric(14, 2), nullable=False),
    Column("rtgs_data", Text, nullable=False),
    Column("rtgs_later", Boolean, nullable=False, default=False, server_default=false()),
    Column("rtgs_done", Boolean, nullable=False, default=False),
    Column("requested_by", String(120), nullable=False),
    Column("created_at", DateTime, nullable=False, server_default=func.now()),
)

balance_reconciliations = Table(
    'pending_balance_reconciliations', metadata,
    Column('request_number', String(40), primary_key=True),
    Column('transporter_name', String(200), nullable=False),
    Column('cutoff', Date, nullable=False),
    Column('amount', Numeric(14,2), nullable=False),
    Column('snapshot', Text, nullable=False),
    Column('updated_at', DateTime, nullable=False),
)

balance_bills = Table(
    'balance_payment_bills', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('transporter_name', String(200), nullable=False),
    Column('requested_by', String(120), nullable=False),
    Column('created_at', DateTime, nullable=False),
    Column('trip_count', Integer, nullable=False),
    Column('amount', Numeric(14,2), nullable=False),
    Column('snapshot', Text, nullable=False),
)

upi_reimbursement_profiles = Table(
    "upi_reimbursement_profiles", metadata,
    Column("user_name", String(120), primary_key=True),
    Column("beneficiary_data", Text, nullable=False),
)

upi_payments = Table(
    "trip_upi_payments", metadata,
    Column("request_number", String(40), primary_key=True),
    Column("amount", Numeric(14, 2), nullable=False),
    Column("rtgs_data", Text, nullable=False),
    Column("rtgs_later", Boolean, nullable=False, default=False, server_default=false()),
    Column("rtgs_done", Boolean, nullable=False, default=False),
    Column("requested_by", String(120), nullable=False),
    Column("created_at", DateTime, nullable=False, server_default=func.now()),
)

billtee_payments = Table(
    'trip_billtee_payments', metadata,
    Column('request_number', String(40), primary_key=True),
    Column('amount', Numeric(14, 2), nullable=False),
    Column('rtgs_data', Text, nullable=False),
    Column('rtgs_later', Boolean, nullable=False, default=False, server_default=false()),
    Column('rtgs_done', Boolean, nullable=False, default=False),
    Column('requested_by', String(120), nullable=False),
    Column('created_at', DateTime, nullable=False, server_default=func.now()),
)

reimbursement_clearings = Table(
    'reimbursement_clearings', metadata,
    Column('kind', String(20), primary_key=True),
    Column('request_number', String(40), primary_key=True),
    Column('amount', Numeric(14, 2), nullable=False),
    Column('cleared_by', String(120), nullable=False),
    Column('cleared_at', DateTime, nullable=False),
)

intake_batches = Table(
    "intake_batches", metadata,
    Column("batch_id", String(40), primary_key=True),
    Column("mode", String(20), nullable=False),
    Column("operator_name", String(120), default=""),
    Column("operator_prompt", Text, default=""),
    Column("ai_draft", Text, nullable=False, default="[]", server_default="[]"),
    Column("ai_summary", Text, default=""),
    Column("model_name", String(80), default=""),
    Column("request_label", String(60), unique=True, index=True),
    Column("dtr_workflow_status", String(30), nullable=False, default="Pending", server_default="Pending", index=True),
    Column("created_at", DateTime, nullable=False, server_default=func.now()),
    Column("updated_at", DateTime, nullable=False, server_default=func.now()),
)

workbook_drafts = Table(
    "workbook_drafts", metadata,
    Column("owner", String(120), primary_key=True),
    Column("version", String(40), nullable=False),
    Column("payload", Text, nullable=False),
)

request_attachments = Table(
    "request_attachments", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("batch_id", String(40), nullable=False, index=True),
    Column("filename", String(255), nullable=False),
    Column("mime_type", String(100), default=""),
    Column("payload", LargeBinary, nullable=False),
)

record_revisions = Table(
    "record_revisions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("request_number", String(40), nullable=False, index=True),
    Column("batch_id", String(40), nullable=True, index=True),
    Column("report_scope", String(20), nullable=False),
    Column("snapshot", Text, nullable=False),
    Column("change_source", String(40), default="manual"),
    Column("edited_by", String(120), default=""),
    Column("created_at", DateTime, nullable=False, server_default=func.now()),
)

activity_logs = Table(
    "activity_logs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_name", String(120), nullable=False, index=True),
    Column("action", String(80), nullable=False, index=True),
    Column("request_number", String(40), default="", index=True),
    Column("details", Text, default=""),
    Column("created_at", DateTime, nullable=False, server_default=func.now(), index=True),
)

# Shared record reads deliberately exclude the invoice blob. Evidence is fetched
# only through ``get_evidence`` after an authorized user asks to view it.
REQUEST_METADATA_COLUMNS = tuple(
    column for column in requests.c if column.name != "source_image"
)
ATTACHMENT_METADATA_COLUMNS = (
    request_attachments.c.id,
    request_attachments.c.batch_id,
    request_attachments.c.filename,
    request_attachments.c.mime_type,
)


def database_url():
    """Use a durable hosted database when configured; SQLite is local-only."""
    return os.getenv("DATABASE_URL") or f"sqlite:///{Path(DATA) / 'project_oneshot.db'}"


def engine_options(url):
    """Bound cloud database waits so Streamlit can report failures instead of hanging."""
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    else:
        options.update({
            "pool_timeout": 10,
            "pool_recycle": 300,
            "connect_args": {
                "connect_timeout": 10,
                "application_name": "project-oneshot-streamlit",
                "options": "-c statement_timeout=30000 -c lock_timeout=5000",
            },
        })
    return options


from .payment_settlement import SettlementStore, metadata as settlement_metadata


class RequestStore(SettlementStore):
    def __init__(self, url=None, *, engine=None):
        url = url or database_url()
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url.removeprefix("postgres://")
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
        self.url = url
        self.engine = engine if engine is not None else create_engine(url, **engine_options(url))
        from .versioned_snapshot import VersionedTripSnapshot
        self._trip_snapshot = VersionedTripSnapshot()
        metadata.create_all(self.engine)
        settlement_metadata.create_all(self.engine)
        self._migrate_existing_database()

    def _migrate_existing_database(self):
        """Keep databases created by the first release compatible in place."""
        columns = {column["name"] for column in inspect(self.engine).get_columns("dtr_requests")}
        additions = {
            "report_scope": "VARCHAR(20) NOT NULL DEFAULT 'DTR'",
            "rtgs_data": "TEXT NOT NULL DEFAULT '{}'",
            "dtr_data": "TEXT NOT NULL DEFAULT '{}'",
            "batch_id": "VARCHAR(40)",
            "rtgs_done": "BOOLEAN NOT NULL DEFAULT FALSE",
        }
        with self.engine.begin() as conn:
            for name, definition in additions.items():
                if name not in columns:
                    conn.execute(text(f"ALTER TABLE dtr_requests ADD COLUMN {name} {definition}"))
                    if name == "rtgs_done":
                        conn.execute(text(
                            "UPDATE dtr_requests SET rtgs_done = TRUE "
                            "WHERE COALESCE(rtgs_advance, 0) > 0 AND report_scope != 'Expense'"
                        ))
        with self.engine.begin() as conn:
            for table in (requests, balance_payments, upi_payments, billtee_payments):
                existing = {c['name'] for c in inspect(conn).get_columns(table.name)}
                if 'rtgs_later' not in existing:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN rtgs_later BOOLEAN NOT NULL DEFAULT FALSE'))
        batch_columns = {column["name"] for column in inspect(self.engine).get_columns("intake_batches")}
        batch_additions = {
            "ai_draft": "TEXT NOT NULL DEFAULT '[]'",
            "ai_summary": "TEXT",
            "model_name": "VARCHAR(80)",
            "request_label": "VARCHAR(60)",
            "dtr_workflow_status": "VARCHAR(30) NOT NULL DEFAULT 'Pending'",
            "updated_at": "TIMESTAMP",
        }
        with self.engine.begin() as conn:
            for name, definition in batch_additions.items():
                if name not in batch_columns:
                    conn.execute(text(f"ALTER TABLE intake_batches ADD COLUMN {name} {definition}"))

    @property
    def is_durable_cloud(self):
        return not self.url.startswith("sqlite")

    @staticmethod
    def _clean_values(values):
        clean = {key: value for key, value in values.items() if key in requests.c and key not in {"id", "request_number"}}
        for field in ("rtgs_data", "dtr_data"):
            if isinstance(clean.get(field), dict):
                clean[field] = json.dumps(clean[field], default=str)
        return clean

    def create(self, values):
        with self.engine.begin() as conn:
            return self._create_record(conn, values)

    def _lock_entry_review(self, conn):
        if conn.dialect.name == "postgresql":
            conn.execute(select(func.pg_advisory_xact_lock(func.hashtext("trip-entry-review"))))
        elif conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    def _entry_duplicate_groups(self, conn, payloads, user):
        from .access_control import PRIVATE_RECORD_USERS
        from .entry_duplicates import matching_entry_groups

        if all(row.get('report_scope') == 'Expense' or row.get('company_name') == 'Empty Vehicle'
               for row in payloads):
            return {}
        query = select(
            requests.c.request_number, requests.c.report_scope, requests.c.status,
            requests.c.trip_date, requests.c.vehicle_number, requests.c.from_location,
            requests.c.to_location, requests.c.branch, requests.c.company_name,
            requests.c.created_by, requests.c.created_at, requests.c.updated_at,
            requests.c.revenue, requests.c.invoice_number, requests.c.dtr_data,
        ).where(
            requests.c.is_archived.is_(False), requests.c.status != 'Cancelled',
            requests.c.report_scope != 'Expense',
        )
        if user in PRIVATE_RECORD_USERS:
            query = query.where(func.trim(requests.c.created_by) == user)
        rows = conn.execute(query).mappings()
        return matching_entry_groups(payloads, map(dict, rows), user)

    def _check_entry_review(self, conn, payloads, user, approved):
        from .entry_duplicates import EntryDuplicateReview, reviewed_entry_versions

        groups = self._entry_duplicate_groups(conn, payloads, user)
        if groups and any(
            key not in approved or str(approved[key]) != str(version)
            for key, version in reviewed_entry_versions(groups).items()
        ):
            raise EntryDuplicateReview(groups)

    def create_trip(self, values, approved=None):
        """Check live matching trips and save only after the current matches are reviewed."""
        with self.engine.begin() as conn:
            self._lock_entry_review(conn)
            self._check_entry_review(conn, [values], values['created_by'], approved or {})
            return self._create_record(conn, values)

    def remove_entry_duplicate(self, payloads, request_number, expected_version, user):
        """Archive a still-matching, unchanged trip and record the removal in Logs."""
        if any(payload.get('created_by') != user for payload in payloads):
            raise ValueError('The signed-in user changed. Reopen duplicate review.')
        with self.engine.begin() as conn:
            self._lock_entry_review(conn)
            row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.request_number == request_number,
            ).with_for_update()).mappings().first()
            from .entry_duplicates import matching_entry_groups
            if (row is None or str(row['updated_at']) != str(expected_version)
                    or not matching_entry_groups(payloads, [row], user)):
                raise ValueError('This record changed or is no longer a match. Reopen duplicate review.')
            original = dict(row)
            source = 'new_entry_duplicate_removal'
            self._archive_duplicate(conn, original, source, user)
            return self._entry_duplicate_groups(conn, payloads, user)

    def _archive_duplicate(self, conn, row, source, user):
        from .entry_duplicates import trip_data

        data = dict(trip_data(row))
        data['_deleted_previous_status'] = row.get('status') or 'Submitted'
        values = {'is_archived': True, 'status': 'Cancelled', 'dtr_data': json.dumps(data, default=str),
                  'updated_at': dt.datetime.now()}
        key = row['request_number']
        self._insert_revision(conn, key, row, 'before_' + source, user)
        conn.execute(update(requests).where(requests.c.request_number == key).values(**values))
        self._insert_revision(conn, key, {**row, **values}, source, user)

    def _create_record(self, conn, values):
        clean = self._clean_values(values)
        result = conn.execute(insert(requests).values(**clean))
        row_id = result.inserted_primary_key[0]
        number = f"REQ-{values['trip_date']:%Y%m}-{row_id:06d}"
        row = conn.execute(update(requests).where(requests.c.id == row_id)
                           .values(request_number=number).returning(*REQUEST_METADATA_COLUMNS)).mappings().one()
        self._insert_revision(conn, number, dict(row), "initial", clean.get("created_by", ""), new_record=True)
        return number

    def create_many(self, values_list):
        with self.engine.begin() as conn:
            return self._create_many(conn, values_list)

    def _create_many(self, conn, values_list):
        return [self._create_record(conn, values) for values in values_list]

    def _create_workbook_records(self, conn, records):
        """Insert workbook rows and their audit trail in batches within one transaction."""
        by_columns = {}
        for record in records:
            clean = self._clean_values(record)
            by_columns.setdefault(tuple(sorted(clean)), []).append(clean)

        for group in by_columns.values():
            for offset in range(0, len(group), 400):
                batch = group[offset:offset + 400]
                inserted = conn.execute(insert(requests).returning(requests.c.id, requests.c.trip_date), batch)
                numbers = {row.id: f"REQ-{row.trip_date:%Y%m}-{row.id:06d}" for row in inserted}
                saved = conn.execute(update(requests).where(requests.c.id.in_(numbers))
                    .values(request_number=case(numbers, value=requests.c.id))
                    .returning(*REQUEST_METADATA_COLUMNS)).mappings().all()
                revisions = conn.execute(insert(record_revisions).returning(
                    record_revisions.c.request_number, record_revisions.c.id), [
                    {"request_number": row["request_number"], "batch_id": row.get("batch_id"),
                     "report_scope": row["report_scope"], "snapshot": self._revision_snapshot(row),
                     "change_source": "initial", "edited_by": row["created_by"]}
                    for row in saved
                ])
                revision_ids = {row.request_number: row.id for row in revisions}
                conn.execute(insert(activity_logs), [
                    self._revision_activity(row["request_number"], row, "initial", row["created_by"],
                                            revision_ids[row["request_number"]], None)
                    for row in saved
                ])

    def load_workbook_draft(self, owner):
        with self.engine.connect() as conn:
            row = conn.execute(select(workbook_drafts).where(workbook_drafts.c.owner == owner)).mappings().first()
        return (row["version"], json.loads(row["payload"])) if row else (None, None)

    def save_workbook_draft(self, owner, expected, draft, records=None, *, review_approved=None):
        """Replace a draft, optionally publishing records in the same transaction."""
        from sqlalchemy.exc import IntegrityError

        version = uuid.uuid4().hex
        condition = (workbook_drafts.c.owner == owner) & (workbook_drafts.c.version == expected)
        try:
            with self.engine.begin() as conn:
                if records is not None:
                    self._lock_entry_review(conn)
                if expected is None:
                    conn.execute(insert(workbook_drafts).values(
                        owner=owner, version=version, payload=json.dumps(draft),
                    ))
                elif draft is None:
                    result = conn.execute(delete(workbook_drafts).where(condition))
                    if result.rowcount != 1:
                        raise ValueError("The workbook changed in another session. Reload the page to continue.")
                else:
                    result = conn.execute(update(workbook_drafts).where(condition).values(
                        version=version, payload=json.dumps(draft),
                    ))
                    if result.rowcount != 1:
                        raise ValueError("The workbook changed in another session. Reload the page to continue.")
                if records is not None:
                    from .vijay_workbook import check_duplicate_trips

                    if review_approved is not None:
                        check_duplicate_trips(records, ())
                        self._check_entry_review(conn, records, owner, review_approved)
                    else:
                        existing = conn.execute(select(requests.c.invoice_number, requests.c.dtr_data).where(
                            requests.c.created_by == owner, requests.c.report_scope != "Expense",
                            requests.c.is_archived.is_(False), requests.c.status != "Cancelled",
                        )).mappings()
                        check_duplicate_trips(records, existing)
                    # Validate archive reference reuse under the same publish lock.
                    from .killbill_link import DOCUMENT, LINK_STATUS, mark_link_received, reject_previously_used, relevant
                    if any(relevant(row) for row in records):
                        # Never mutate the client-side preview/retry payload.
                        records = [{**record, "dtr_data": dict(record["dtr_data"])} if isinstance(record.get("dtr_data"), dict) else dict(record) for record in records]
                        seen = set()
                        saved_links = conn.execute(select(requests.c.dtr_data).where(
                            requests.c.created_by == owner, requests.c.is_archived.is_(False),
                            requests.c.status != "Cancelled",
                            requests.c.dtr_data.contains(DOCUMENT),
                        )).scalars()
                        for raw in saved_links:
                            data = json.loads(raw or "{}")
                            if data.get(LINK_STATUS) == "linked" and data.get(DOCUMENT):
                                seen.add(data[DOCUMENT])
                        reject_previously_used(records, seen)
                        for record in records:
                            if relevant(record):
                                mark_link_received(record)
                    self._create_workbook_records(conn, records)
        except IntegrityError:
            if expected is None:
                raise ValueError("A workbook was opened in another session. Reload the page to continue.") from None
            raise
        return version if draft is not None else None

    def sync_batch_records(self, batch_id, report_scope, values_list, edited_by="", change_source="manual"):
        """Atomically update/add rows; removed editor rows are retained as Cancelled."""
        numbers = []
        with self.engine.begin() as conn:
            existing = [dict(row) for row in conn.execute(
                select(*REQUEST_METADATA_COLUMNS).where(
                    requests.c.batch_id == batch_id, requests.c.report_scope == report_scope,
                    requests.c.status != "Cancelled",
                ).order_by(requests.c.id)
            ).mappings()]
            for index, values in enumerate(values_list):
                clean = self._clean_values({**values, "batch_id": batch_id, "report_scope": report_scope})
                clean["updated_at"] = dt.datetime.now()
                if index < len(existing):
                    number = existing[index]["request_number"]
                    self._insert_revision(conn, number, existing[index], "before_" + change_source, edited_by)
                    conn.execute(update(requests).where(requests.c.request_number == number).values(**clean))
                    row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(requests.c.request_number == number)).mappings().first()
                    self._insert_revision(conn, number, dict(row), change_source, edited_by)
                else:
                    result = conn.execute(insert(requests).values(**clean))
                    row_id = result.inserted_primary_key[0]
                    number = f"REQ-{values['trip_date']:%Y%m}-{row_id:06d}"
                    conn.execute(update(requests).where(requests.c.id == row_id).values(request_number=number))
                    row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(requests.c.id == row_id)).mappings().first()
                    self._insert_revision(conn, number, dict(row), change_source, edited_by)
                numbers.append(number)
            for old in existing[len(values_list):]:
                conn.execute(update(requests).where(requests.c.id == old["id"]).values(
                    status="Cancelled", updated_at=dt.datetime.now(),
                ))
                old["status"] = "Cancelled"
                self._insert_revision(conn, old["request_number"], old, change_source, edited_by)
        return numbers

    def update(self, request_number, values, change_source="manual", edited_by="", expected_version=None):
        clean = {key: value for key, value in values.items() if key in requests.c and key not in {"id", "request_number", "created_at"}}
        for field in ("rtgs_data", "dtr_data"):
            if isinstance(clean.get(field), dict):
                clean[field] = json.dumps(clean[field], default=str)
        clean["updated_at"] = dt.datetime.now()
        with self.engine.begin() as conn:
            original = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.request_number == request_number).with_for_update()).mappings().first()
            if not original:
                raise ValueError('This record no longer exists.')
            if expected_version is not None and str(original.get('updated_at')) != str(expected_version):
                raise ValueError('This record changed while you were editing. Close and reopen it before saving; no changes were overwritten.')
            if original.get('report_scope') == 'Expense' and 'dtr_data' in clean:
                clean.update(expense_summary({**dict(original), **clean}))
            self._insert_revision(conn, request_number, dict(original), "before_" + change_source, edited_by)
            conn.execute(update(requests).where(requests.c.request_number == request_number).values(**clean))
            row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(requests.c.request_number == request_number)).mappings().first()
            if row:
                self._insert_revision(conn, request_number, dict(row), change_source, edited_by or clean.get("created_by", ""))
        return dict(row) if row else None

    def update_many(self, changes, change_source="manual", edited_by="", expected_versions=None):
        """Update several records and their audit revisions in one transaction."""
        updated = 0
        with self.engine.begin() as conn:
            for request_number, values in changes:
                if expected_versions is not None:
                    current = conn.execute(select(requests.c.updated_at).where(
                        requests.c.request_number == request_number,
                    ).with_for_update()).first()
                    if current is None or current.updated_at != expected_versions.get(request_number):
                        raise ValueError("Record changed since the DTR was opened")
                original = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                    requests.c.request_number == request_number).with_for_update()).mappings().first()
                if original:
                    self._insert_revision(conn, request_number, dict(original), "before_" + change_source, edited_by)
                clean = {key: value for key, value in values.items() if key in requests.c and key not in {"id", "request_number", "created_at"}}
                for field in ("rtgs_data", "dtr_data"):
                    if isinstance(clean.get(field), dict):
                        clean[field] = json.dumps(clean[field], default=str)
                clean["updated_at"] = dt.datetime.now()
                result = conn.execute(update(requests).where(requests.c.request_number == request_number).values(**clean))
                if not result.rowcount:
                    continue
                row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(requests.c.request_number == request_number)).mappings().first()
                if row:
                    self._insert_revision(conn, request_number, dict(row), change_source, edited_by or clean.get("created_by", ""))
                    updated += 1
        return updated

    @staticmethod
    def _revision_snapshot(values):
        excluded = {"source_image"}
        return json.dumps({key: value for key, value in values.items() if key not in excluded}, default=str)

    def _insert_revision(self, conn, request_number, values, change_source, edited_by, *, new_record=False):
        previous = None
        if not new_record:
            previous = conn.execute(select(record_revisions.c.id).where(
                record_revisions.c.request_number == request_number
            ).order_by(record_revisions.c.id.desc()).limit(1)).scalar_one_or_none()
        inserted = conn.execute(insert(record_revisions).values(
            request_number=request_number, batch_id=values.get("batch_id"),
            report_scope=values.get("report_scope", ""), snapshot=self._revision_snapshot(values),
            change_source=change_source, edited_by=edited_by,
        ))
        if not change_source.startswith('before_'):
            conn.execute(insert(activity_logs).values(**self._revision_activity(
                request_number, values, change_source, edited_by, inserted.inserted_primary_key[0], previous,
            )))

    def _revision_activity(self, request_number, values, change_source, edited_by, revision_id, previous):
        after = json.loads(self._revision_snapshot({**values, 'request_number': request_number}))
        action = ('Deleted record' if after.get('is_archived') or after.get('status') == 'Cancelled'
                  else 'Created record' if previous is None else 'Updated record')
        from .audit_view import object_value
        dtr = object_value(after.get('dtr_data'))
        dtr = dtr if isinstance(dtr, dict) else {}
        summary = {key: after.get(key) for key in ('request_number', 'report_scope', 'trip_date',
            'branch', 'vehicle_number', 'invoice_number', 'expense_type', 'beneficiary_name')}
        summary['lr_number'] = dtr.get('LR No.', '')
        return {
            'user_name': edited_by or values.get('created_by') or 'System',
            'action': action, 'request_number': request_number,
            'details': json.dumps({'audit_version': 1, 'source': change_source, 'message': change_source,
                                   'revision_id': revision_id, 'previous_revision_id': previous,
                                   'after': summary}, default=str),
        }

    def get(self, request_number):
        with self.engine.connect() as conn:
            row = conn.execute(
                select(*REQUEST_METADATA_COLUMNS)
                .where(requests.c.request_number == request_number)
            ).mappings().first()
        return dict(row) if row else None

    def custom_company_names(self, *, _conn=None):
        """Keep explicitly added companies available even after their trips are archived."""
        with (self.engine.connect() if _conn is None else nullcontext(_conn)) as conn:
            rows = conn.execute(select(requests.c.company_name, requests.c.dtr_data).where(
                requests.c.dtr_data.contains('"_custom_company_name"')
            )).mappings()
            names = set()
            for row in rows:
                try:
                    data = json.loads(row['dtr_data'] or '{}')
                except (TypeError, ValueError):
                    continue
                if isinstance(data, dict) and data.get('_custom_company_name') and row['company_name']:
                    names.add(str(row['company_name']).strip())
        return sorted(names, key=str.casefold)

    def get_evidence(self, request_number):
        """Load the evidence bytes for exactly one record, on demand."""
        if not request_number:
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                select(
                    requests.c.source_filename,
                    requests.c.source_mime_type,
                    requests.c.source_image,
                ).where(requests.c.request_number == request_number)
            ).mappings().first()
        return dict(row) if row else None

    def attach_evidence(self, request_number, filename, mime_type, payload, edited_by=""):
        """Attach evidence once; never overwrite evidence already stored on a record."""
        if not request_number or not payload:
            return False
        with self.engine.begin() as conn:
            result = conn.execute(
                update(requests).where(
                    requests.c.request_number == request_number,
                    requests.c.source_image.is_(None),
                ).values(
                    source_filename=filename,
                    source_mime_type=mime_type,
                    source_image=payload,
                    updated_at=dt.datetime.now(),
                )
            )
            if not result.rowcount:
                return False
            row = conn.execute(
                select(*REQUEST_METADATA_COLUMNS).where(requests.c.request_number == request_number)
            ).mappings().first()
            self._insert_revision(conn, request_number, dict(row), "pending_invoice_match", edited_by)
        return True

    def delete_duplicate_copies(self, selected, expected_versions, user, find_duplicates):
        """Recheck duplicates under row locks and soft-delete the selected copies atomically."""
        if user != 'Sid':
            raise ValueError('Only Sid can use duplicate review.')
        selected = list(dict.fromkeys(selected))
        if not selected:
            raise ValueError('Select at least one duplicate copy.')
        with self.engine.begin() as conn:
            active = [dict(r) for r in conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.status != 'Cancelled', requests.c.is_archived.is_(False)
            ).order_by(requests.c.id).with_for_update()).mappings()]
            copies = {r['request_number']: r for r in find_duplicates(active)}
            current = {r['request_number']: r for r in active}
            if any(key not in current or str(current[key].get('updated_at')) != str(version)
                   for key, version in expected_versions.items()):
                raise ValueError('Records changed while you were reviewing. No records were deleted.')
            if any(key not in copies or key not in expected_versions for key in selected):
                raise ValueError('Selection is no longer a duplicate copy. No records were deleted.')
            for key in selected:
                self._archive_duplicate(conn, copies[key], 'dashboard_duplicate_delete', user)
        return len(selected)

    def delete_request(self, request_number):
        """Permanently delete one unified record and its revision history."""
        with self.engine.begin() as conn:
            conn.execute(delete(record_revisions).where(record_revisions.c.request_number == request_number))
            conn.execute(delete(trip_notes).where(trip_notes.c.request_number == request_number))
            return conn.execute(delete(requests).where(requests.c.request_number == request_number)).rowcount

    def send_balance_payment(self, request_number, user, _conn=None, expected_amount=None):
        """Queue one balance payment per trip, atomically, without copying the trip."""
        from contextlib import nullcontext
        with (nullcontext(_conn) if _conn is not None else self.engine.begin()) as conn:
            from .balance_reconciliation import balance_view
            closing = [dict(r) for r in conn.execute(select(balance_reconciliations).order_by(
                balance_reconciliations.c.request_number).with_for_update()).mappings()]
            if closing:
                source = [dict(r) for r in conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                    requests.c.is_archived.is_(False), requests.c.status != 'Cancelled')).mappings()]
                queued = {p['request_number']:dict(p) for p in conn.execute(select(balance_payments)).mappings()}
                view, _ = balance_view(source, queued, closing)
                row = next((r for r in view if r['request_number'] == request_number), None)
            else:
                row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                    requests.c.request_number == request_number,
                ).with_for_update()).mappings().first()
            if not row or not (can_send_balance(user, row) or (user in PENDING_PAYMENT_USERS and row.get('report_scope') != 'Expense' and not row.get('is_archived') and row.get('status') != 'Cancelled')):
                raise ValueError("You cannot request a balance payment for this record.")
            existing = conn.execute(select(balance_payments.c.request_number).where(
                balance_payments.c.request_number == request_number,
            )).first()
            if existing:
                return False
            amount = row.get("balance_amount") or 0
            if amount <= 0:
                raise ValueError("This trip has no positive balance payable.")
            if expected_amount is not None:
                from .balance_reconciliation import money
                if money(amount) != money(expected_amount):
                    raise ValueError('The pending balance changed. Refresh and review before sending. No payments were sent.')
            data = row.get("rtgs_data") or {}
            data = json.loads(data) if isinstance(data, str) else dict(data)
            data.update(AMOUNT=float(amount), BNF_NAME=data.get("BNF_NAME") or row.get("beneficiary_name", ""))
            if row.get('_balance_credit_applied'):
                data['_balance_credit_applied'] = row['_balance_credit_applied']
                data['_balance_reconciliation_id'] = row['_balance_reconciliation_id']
            data["REMARK"] = str(data.get("REMARK") or row.get("notes") or "") + " Balance Payment"
            data["Origin Area"] = row.get("branch", "")
            data["_payment_kind"] = "balance"
            data["_payment_id"] = BALANCE_PREFIX + request_number
            conn.execute(insert(balance_payments).values(
                request_number=request_number, amount=amount,
                rtgs_data=json.dumps(data, default=str), requested_by=user, rtgs_done=False,
            ))
            conn.execute(insert(activity_logs).values(
                user_name=user, action="Sent for Balance Payment", request_number=request_number,
                details=f"Balance RTGS requested: {amount}",
            ))
        return True

    def list_balance_reconciliations(self):
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(select(balance_reconciliations)).mappings()]

    def list_balance_payments(self):
        with self.engine.connect() as conn:
            payments = conn.execute(select(balance_payments)).mappings().all()
            from .payment_settlement import payment_records,annotate_queues
            settlements=[dict(r) for r in conn.execute(select(payment_records)).mappings()]
        return annotate_queues({row["request_number"]:dict(row) for row in payments},settlements)

    def send_upi_payment(self, request_number, user, _conn=None):
        from contextlib import nullcontext
        with (nullcontext(_conn) if _conn is not None else self.engine.begin()) as conn:
            row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.request_number == request_number,
            ).with_for_update()).mappings().first()
            sid_eligible = row and user in PENDING_PAYMENT_USERS and row.get('report_scope') != 'Expense' and not row.get('is_archived') and row.get('status') != 'Cancelled' and float(row.get('upi') or 0) > 0
            if not row or not (can_send_upi(user, row) or sid_eligible):
                raise ValueError("Only Nitish can request UPI payments for his eligible trips.")
            if conn.execute(select(upi_payments.c.request_number).where(
                upi_payments.c.request_number == request_number)).first():
                return False
            amount = row['upi']
            data = json.loads(row.get('rtgs_data') or '{}')
            profile = conn.execute(select(upi_reimbursement_profiles.c.beneficiary_data).where(
                upi_reimbursement_profiles.c.user_name == reimbursement_owner(row))).scalar_one_or_none()
            beneficiary = json.loads(profile or '{}')
            required = ('BNF_NAME', 'BENE_ACC_NO', 'BENE_IFSC')
            if not all(str(beneficiary.get(key) or '').strip() for key in required):
                raise ValueError('UPI reimbursement bank details are not configured. Contact the administrator.')
            data.update({key: str(beneficiary[key]).strip() for key in required})
            data['AMOUNT'] = float(amount)
            data.update(REMARK=str(data.get('REMARK') or row.get('notes') or '') + ' UPI Payment',
                        _payment_kind='upi', _payment_id=UPI_PREFIX + request_number)
            data['Origin Area'] = row.get('branch','')
            conn.execute(insert(upi_payments).values(request_number=request_number, amount=amount,
                rtgs_data=json.dumps(data), requested_by=user, rtgs_done=False))
            conn.execute(insert(activity_logs).values(user_name=user, action='Sent for UPI',
                request_number=request_number, details=f'UPI RTGS requested: {amount}'))
        return True

    def pending_upi_profiles(self, user):
        if user not in PENDING_PAYMENT_USERS:
            raise ValueError('You do not have access to Pending Payments.')
        with self.engine.connect() as conn:
            return {row['user_name']: json.loads(row['beneficiary_data'] or '{}')
                    for row in conn.execute(select(upi_reimbursement_profiles)).mappings()}

    def reimbursement_clearings(self, user, kind):
        if user not in PENDING_PAYMENT_USERS or kind not in ('upi', 'billtee'):
            raise ValueError('You do not have access to this ledger.')
        with self.engine.connect() as conn:
            return {row['request_number']: row['amount'] for row in conn.execute(
                select(reimbursement_clearings).where(reimbursement_clearings.c.kind == kind)
            ).mappings()}

    def clear_reimbursements(self, user, kind, selected):
        """Clear selected reimbursement trips atomically after rechecking the live rows."""
        if user not in PENDING_PAYMENT_USERS or kind not in ('upi', 'billtee'):
            raise ValueError('You do not have access to this ledger.')
        if not isinstance(selected, dict) or not selected or len(selected) > 1000:
            raise ValueError('Select valid trips to clear.')
        with self.engine.begin() as conn:
            current = {row['request_number']: dict(row) for row in conn.execute(
                select(*REQUEST_METADATA_COLUMNS).where(requests.c.request_number.in_(selected))
                .order_by(requests.c.request_number).with_for_update()
            ).mappings()}
            if set(current) != set(selected):
                raise ValueError('A selected trip is unavailable. Refresh and review.')
            from .payment_settlement import money
            existing = {row['request_number']: money(row['amount']) for row in conn.execute(
                select(reimbursement_clearings).where(
                    reimbursement_clearings.c.kind == kind,
                    reimbursement_clearings.c.request_number.in_(sorted(selected)),
                ).with_for_update()
            ).mappings()}
            owners = set()
            updates = []
            for number, expected_version in sorted(selected.items()):
                row = current[number]
                if (row['is_archived'] or row['status'] == 'Cancelled' or row['report_scope'] == 'Expense'
                        or str(row['updated_at']) != str(expected_version)):
                    raise ValueError('A selected trip changed. Refresh and review.')
                owners.add(reimbursement_owner(row))
                original = money(json.loads(row.get('dtr_data') or '{}').get('Billtee') if kind == 'billtee' else row['upi'])
                if original <= 0 or existing.get(number, money(0)) >= original:
                    raise ValueError('A selected trip is already cleared or has no amount to clear.')
                updates.append((number, original, original - existing.get(number, money(0))))
            if len(owners) != 1:
                raise ValueError('Select trips from one payer at a time.')
            cleared_at = dt.datetime.now()
            new_rows = []
            existing_rows = []
            logs = []
            for number, original, increment in updates:
                if number in existing:
                    existing_rows.append({'trip_number': number, 'clearance_amount': original})
                else:
                    new_rows.append(dict(kind=kind, request_number=number, amount=original,
                                         cleared_by=user, cleared_at=cleared_at))
                logs.append(dict(user_name=user, action=f'Cleared {kind.upper()} reimbursement',
                                 request_number=number, details=f'Cleared {increment} of {original}'))
            if new_rows:
                conn.execute(insert(reimbursement_clearings), new_rows)
            if existing_rows:
                conn.execute(update(reimbursement_clearings).where(
                    reimbursement_clearings.c.kind == kind,
                    reimbursement_clearings.c.request_number == bindparam('trip_number'),
                ).values(amount=bindparam('clearance_amount'), cleared_by=user, cleared_at=cleared_at),
                    existing_rows)
            conn.execute(insert(activity_logs), logs)
        return len(updates)

    def send_pending_payments(self, selected, kind, user):
        if user not in PENDING_PAYMENT_USERS or kind not in ('balance', 'upi', 'billtee'):
            raise ValueError('You do not have access to Pending Payments.')
        with self.engine.begin() as conn:
            if kind == 'balance':
                # Lock all closing balances first in a stable order, including when
                # a batch contains multiple opening balances, to avoid lock inversions.
                conn.execute(select(balance_reconciliations.c.request_number).order_by(
                    balance_reconciliations.c.request_number).with_for_update()).all()
            sent = 0
            bill_rows = {}
            for number, version in sorted(selected.items()):
                expected_amount = version.get('amount') if isinstance(version, dict) else None
                version = version['updated_at'] if isinstance(version, dict) else version
                if kind == 'balance' and number.startswith('BALREC-'):
                    from .balance_reconciliation import reconciliation_row
                    closing = conn.execute(select(balance_reconciliations).where(
                        balance_reconciliations.c.request_number == number).with_for_update()).mappings().first()
                    row = reconciliation_row(dict(closing)) if closing else None
                else:
                    row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                        requests.c.request_number == number).with_for_update()).mappings().first()
                if not row or str(row.get('updated_at')) != str(version):
                    raise ValueError('A selected trip changed. Refresh and review before sending. No payments were sent.')
                if kind == 'balance':
                    if str(row.get('ownership_type') or '').lower().startswith('own'):
                        raise ValueError('Own-vehicle profit is not a transporter balance payment.')
                    raw = row.get('rtgs_data') or {}
                    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
                    if not all(str(data.get(key) or (row.get('beneficiary_name') if key == 'BNF_NAME' else '') or '').strip()
                               for key in ('BNF_NAME','BENE_ACC_NO','BENE_IFSC')):
                        raise ValueError('Complete the transporter beneficiary bank details before sending.')
                    newly_sent = self.send_balance_payment(number, user, _conn=conn, expected_amount=expected_amount)
                    sent += newly_sent
                    if newly_sent:
                        from .balance_bill_v3 import bill_group_key
                        key = bill_group_key(row)
                        queued_amount = conn.execute(select(balance_payments.c.amount).where(balance_payments.c.request_number == number)).scalar_one()
                        bill_rows.setdefault(key, []).append((dict(row), queued_amount))
                elif kind == 'billtee':
                    if row.get('report_scope') == 'Expense' or row.get('is_archived') or row.get('status') == 'Cancelled':
                        raise ValueError('Choose an active trip record.')
                    payload = json.loads(row.get('rtgs_data') or '{}')
                    profile = conn.execute(select(upi_reimbursement_profiles.c.beneficiary_data).where(
                        upi_reimbursement_profiles.c.user_name == reimbursement_owner(row))).scalar_one_or_none()
                    beneficiary = json.loads(profile or '{}')
                    payload.update({field:str(beneficiary.get(field) or '').strip()
                                    for field in ('BNF_NAME','BENE_ACC_NO','BENE_IFSC')})
                    if not all(str(payload.get(field) or '').strip() for field in ('BNF_NAME','BENE_ACC_NO','BENE_IFSC')):
                        raise ValueError('Billtee reimbursement bank details are not configured for this branch head.')
                    from decimal import Decimal, InvalidOperation
                    try:
                        value = Decimal(str(json.loads(row.get('dtr_data') or '{}').get('Billtee') or 0))
                    except InvalidOperation:
                        raise ValueError('This trip has no valid Billtee amount.')
                    if not value.is_finite() or value <= 0:
                        raise ValueError('This trip has no positive Billtee amount.')
                    if conn.execute(select(billtee_payments.c.request_number).where(billtee_payments.c.request_number == number)).first():
                        continue
                    payload.update(AMOUNT=float(value), _payment_kind='billtee', _payment_id='BILLTEE:' + number)
                    payload['REMARK'] = str(payload.get('REMARK') or row.get('notes') or '') + ' Billtee Payment'
                    payload['Origin Area'] = row.get('branch', '')
                    conn.execute(insert(billtee_payments).values(request_number=number, amount=value,
                        rtgs_data=json.dumps(payload), rtgs_done=False, requested_by=user))
                    conn.execute(insert(activity_logs).values(user_name=user, action='Sent for Billtee',
                        request_number=number, details=f'Billtee RTGS requested: {value}'))
                    sent += 1
                else:
                    sent += self.send_upi_payment(number, user, _conn=conn)
            if bill_rows:
                from .balance_bill_v3 import make_bill, totals
                from zoneinfo import ZoneInfo
                for rows in bill_rows.values():
                    snapshot = make_bill(rows, user)
                    conn.execute(insert(balance_bills).values(
                        transporter_name=snapshot['transporter'], requested_by=user,
                        created_at=dt.datetime.now(ZoneInfo('Asia/Kolkata')).replace(tzinfo=None),
                        trip_count=len(rows), amount=totals(snapshot)['grand_total'],
                        snapshot=json.dumps(snapshot, default=str),
                    ))
            return sent

    def list_balance_bills(self, user):
        if user not in PENDING_PAYMENT_USERS:
            raise ValueError('You do not have access to transporter bills.')
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(
                balance_bills.c.id, balance_bills.c.transporter_name, balance_bills.c.created_at,
                balance_bills.c.trip_count, balance_bills.c.amount,
            ).order_by(balance_bills.c.id.desc())).mappings()]

    def get_balance_bill(self, bill_id, user):
        if user not in PENDING_PAYMENT_USERS:
            raise ValueError('You do not have access to transporter bills.')
        with self.engine.connect() as conn:
            row = conn.execute(select(balance_bills).where(balance_bills.c.id == bill_id)).mappings().first()
            if not row:
                raise ValueError('This transporter bill was not found.')
            snapshot = json.loads(row['snapshot'])
            if snapshot.get('settlement_tracking'):
                from .payment_settlement import payment_records,settlement_view,money
                records=[dict(r) for r in conn.execute(select(payment_records)).mappings()]
                _,confirmed=settlement_view([],[],records)
                snapshot['confirmed_paid_amount']=str(sum((confirmed.get(item['balance_queue_id'],money(0)) for item in snapshot['rows']),money(0)))
                statuses={item['request_number']:confirmed.get(item['balance_queue_id'],money(0))>=money(item['queued_amount']) for item in snapshot['rows']}
                return {**snapshot,'bill_number':f'BP-{row["id"]:06d}','created_at':str(row['created_at']),'payment_status':statuses}
            statuses = dict(conn.execute(select(balance_payments.c.request_number, balance_payments.c.rtgs_done).where(
                balance_payments.c.request_number.in_([item['request_number'] for item in snapshot['rows']]),
            )).all())
            return {**snapshot, 'bill_number':f'BP-{row["id"]:06d}', 'created_at':str(row['created_at']),
                    'payment_status':statuses}

    def _active_trip_note_requests(self, user):
        if user != 'Shyam':
            raise ValueError('Only Shyam can access trip notes.')
        return (
            requests.c.report_scope != 'Expense',
            requests.c.is_archived.is_(False),
            requests.c.status.is_distinct_from('Cancelled'),
        )

    def trip_numbers_with_notes(self, request_numbers, user):
        return set(self._trip_note_fields(request_numbers, user))

    def trip_remarks(self, request_numbers, user):
        return dict(self._trip_note_fields(request_numbers, user, trip_notes.c.note))

    def _trip_note_fields(self, request_numbers, user, *fields):
        active_trip = self._active_trip_note_requests(user)
        if not request_numbers:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(select(trip_notes.c.request_number, *fields).join(requests).where(
                trip_notes.c.request_number.in_(request_numbers), *active_trip,
            ))
            return rows.all() if fields else rows.scalars().all()

    def get_trip_note(self, request_number, user):
        active_trip = self._active_trip_note_requests(user)
        with self.engine.connect() as conn:
            row = conn.execute(select(trip_notes.c.note, trip_notes.c.created_at).join(requests).where(
                trip_notes.c.request_number == request_number, *active_trip,
            )).mappings().first()
            return dict(row) if row else None

    def change_trip_note(self, request_number, user, note):
        """Save a private note, or remove it when note is None."""
        active_trip = self._active_trip_note_requests(user)
        if note is not None:
            if len(note.encode('utf-16-le')) // 2 > TRIP_NOTE_LIMIT or not note.strip():
                raise ValueError(f'Enter a note between 1 and {TRIP_NOTE_LIMIT} characters.')
            note = note.strip()

        with self.engine.begin() as conn:
            trip = conn.execute(select(requests.c.id).where(
                requests.c.request_number == request_number, *active_trip,
            ).with_for_update()).scalar_one_or_none()
            if trip is None:
                raise ValueError('Choose an active trip record.')
            match = trip_notes.c.request_number == request_number
            if note is None:
                conn.execute(delete(trip_notes).where(match))
            elif not conn.execute(update(trip_notes).where(match).values(note=note)).rowcount:
                conn.execute(insert(trip_notes).values(
                    request_number=request_number, note=note,
                    created_at=dt.datetime.now(ZoneInfo('Asia/Kolkata')).replace(tzinfo=None),
                ))

    def mark_invoice_receipts(self, changes, user):
        """Save a receipt batch in one transaction, including its audit history."""
        if user not in {'Shyam', 'Vijay'}:
            raise ValueError('Only Shyam and Vijay can acknowledge invoice hard copies.')
        with self.engine.begin() as conn:
            return sum(self.mark_invoice_received(key, user, received=value, _conn=conn)
                       for key, value in sorted(changes.items()))

    def mark_invoice_received(self, request_number, user, received=True, _conn=None):
        """Set the desired receipt state atomically, preserving pre-receipt LR fields."""
        if user not in {'Shyam', 'Vijay'}:
            raise ValueError('Only Shyam and Vijay can acknowledge invoice hard copies.')
        from contextlib import nullcontext
        with (nullcontext(_conn) if _conn is not None else self.engine.begin()) as conn:
            row = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.request_number == request_number).with_for_update()).mappings().first()
            if not row or row.get('report_scope') == 'Expense' or row.get('is_archived') or row.get('status') == 'Cancelled':
                raise ValueError('Choose an active trip record.')
            if user == 'Vijay' and row.get('created_by') != user:
                raise ValueError('Vijay can only update LR receipts on his own records.')
            data = json.loads(row.get('dtr_data') or '{}')
            if (data.get('_hard_copy_received_by') in {'Shyam', 'Vijay'}) == bool(received):
                return False
            if received:
                date = dt.datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()
                data['_hard_copy_previous'] = {key: data[key] for key in ('LR Status', 'Received Date') if key in data}
                data.update({'LR Status': 'Received', 'Received Date': date,
                             '_hard_copy_received_by': user})
            else:
                previous = data.pop('_hard_copy_previous', None)
                if previous is None:
                    # Receipts recorded before reversible ticks shipped already have audit snapshots.
                    snapshot = conn.execute(select(record_revisions.c.snapshot).where(
                        record_revisions.c.request_number == request_number,
                        record_revisions.c.change_source == 'before_invoice_received',
                    ).order_by(record_revisions.c.id.desc()).limit(1)).scalar_one_or_none()
                    original = json.loads(snapshot or '{}').get('dtr_data') or '{}'
                    original = json.loads(original) if isinstance(original, str) else original
                    previous = {key: original[key] for key in ('LR Status', 'Received Date') if key in original}
                for key in ('LR Status', 'Received Date'):
                    if key in previous:
                        data[key] = previous[key]
                    else:
                        data.pop(key, None)
                data.pop('_hard_copy_received_by', None)
            source = 'invoice_received' if received else 'invoice_receipt_reversed'
            self._insert_revision(conn, request_number, dict(row), 'before_' + source, user)
            values = {'dtr_data': json.dumps(data), 'updated_at': dt.datetime.now()}
            conn.execute(update(requests).where(requests.c.request_number == request_number).values(**values))
            self._insert_revision(conn, request_number, {**dict(row), **values}, source, user)
            conn.execute(insert(activity_logs).values(user_name=user,
                action='Invoice hard copy received' if received else 'Invoice hard copy receipt reversed',
                request_number=request_number, details=f'Received on {date}' if received else 'Previous LR status and received date restored'))
        return True

    def list_billtee_payments(self):
        with self.engine.connect() as conn:
            return {row['request_number']:dict(row) for row in conn.execute(select(billtee_payments)).mappings()}

    def update_billtee_payment(self, payment_id, data, user):
        if user != 'Nikhat' or not payment_id.startswith('BILLTEE:') or not math.isfinite(float(data['AMOUNT'])) or float(data['AMOUNT']) < 0:
            raise ValueError('Invalid Billtee payment correction.')
        with self.engine.begin() as conn:
            original = conn.execute(select(billtee_payments.c.rtgs_data).where(
                billtee_payments.c.request_number == payment_id.removeprefix('BILLTEE:')).with_for_update()).scalar_one_or_none()
            if original is None:
                raise ValueError('Payment no longer exists.')
            conn.execute(update(billtee_payments).where(billtee_payments.c.request_number == payment_id.removeprefix('BILLTEE:')).values(
                amount=data['AMOUNT'], rtgs_data=json.dumps({**data, '_payment_kind':'billtee', '_payment_id':payment_id}, default=str)))
            conn.execute(insert(activity_logs).values(user_name=user, action='Updated Billtee RTGS', request_number=payment_id.removeprefix('BILLTEE:'), details=json.dumps({'audit_version': 1, 'before': {'rtgs_data': json.loads(original)}, 'after': {'rtgs_data': data}}, default=str)))

    def list_upi_payments(self):
        with self.engine.connect() as conn:
            rows = conn.execute(select(upi_payments)).mappings().all()
        return {row['request_number']: dict(row) for row in rows}

    def update_upi_payment(self, payment_id, data, user):
        if user != 'Nikhat' or not payment_id.startswith(UPI_PREFIX) or float(data['AMOUNT']) < 0:
            raise ValueError('Invalid UPI payment correction.')
        number = payment_id.removeprefix(UPI_PREFIX)
        data = {**data, '_payment_kind': 'upi', '_payment_id': payment_id}
        with self.engine.begin() as conn:
            original = conn.execute(select(upi_payments.c.rtgs_data).where(
                upi_payments.c.request_number == payment_id.removeprefix(UPI_PREFIX)).with_for_update()).scalar_one_or_none()
            if original is None:
                raise ValueError('Payment no longer exists.')
            conn.execute(update(upi_payments).where(upi_payments.c.request_number == number).values(
                amount=data['AMOUNT'], rtgs_data=json.dumps(data, default=str)))
            conn.execute(insert(activity_logs).values(user_name=user, action='Updated UPI RTGS',
                request_number=number, details=json.dumps({'audit_version': 1, 'before': {'rtgs_data': json.loads(original)}, 'after': {'rtgs_data': data}}, default=str)))

    def update_balance_payment(self, payment_id, data, user):
        if user != "Nikhat":
            raise ValueError("Only Nikhat can correct RTGS payment details.")
        if not payment_id.startswith(BALANCE_PREFIX) or float(data["AMOUNT"]) < 0:
            raise ValueError("Invalid balance payment correction.")
        number = payment_id.removeprefix(BALANCE_PREFIX)
        data = {**data, "_payment_kind": "balance", "_payment_id": payment_id}
        with self.engine.begin() as conn:
            original = conn.execute(select(balance_payments.c.rtgs_data).where(
                balance_payments.c.request_number == payment_id.removeprefix(BALANCE_PREFIX)).with_for_update()).scalar_one_or_none()
            if original is None:
                raise ValueError('Payment no longer exists.')
            preserved=json.loads(original) if isinstance(original,str) else dict(original)
            if preserved.get('_settlement_batch'):
                from .payment_settlement import money
                if money(data['AMOUNT']) != money(preserved.get('AMOUNT')):
                    raise ValueError('This is a tracked balance batch. Record actual paid amounts in Pending Payments; its requested amount cannot be rewritten.')
            data={**{k:v for k,v in preserved.items() if k.startswith('_')},**data}
            for key in ('_source_request_number','_settlement_batch'):
                if key in preserved: data[key]=preserved[key]
            conn.execute(update(balance_payments).where(
                balance_payments.c.request_number == number,
            ).values(amount=data["AMOUNT"], rtgs_data=json.dumps(data, default=str)))
            conn.execute(insert(activity_logs).values(
                user_name=user, action="Updated balance RTGS", request_number=number,
                details=json.dumps({'audit_version': 1, 'before': {'rtgs_data': json.loads(original)}, 'after': {'rtgs_data': data}}, default=str),
            ))

    def mark_rtgs_done(self, request_numbers, done=True, edited_by="System", later=False):
        """Persist the RTGS download status for the selected trip records."""
        request_numbers = [number for number in request_numbers if number]
        if not request_numbers:
            return 0
        with self.engine.begin() as conn:
            balance_numbers = [number.removeprefix(BALANCE_PREFIX) for number in request_numbers if number.startswith(BALANCE_PREFIX)]
            upi_numbers = [number.removeprefix(UPI_PREFIX) for number in request_numbers if number.startswith(UPI_PREFIX)]
            billtee_numbers = [number.removeprefix('BILLTEE:') for number in request_numbers if number.startswith('BILLTEE:')]
            request_numbers = [number for number in request_numbers if not number.startswith((BALANCE_PREFIX, UPI_PREFIX, 'BILLTEE:'))]
            for table, numbers, prefix in ((billtee_payments, billtee_numbers, 'BILLTEE:'),
                    (upi_payments, upi_numbers, UPI_PREFIX), (balance_payments, balance_numbers, BALANCE_PREFIX),
                    (requests, request_numbers, '')):
                if not numbers:
                    continue
                for old in conn.execute(select(table.c.request_number, table.c.rtgs_done, table.c.rtgs_later).where(
                        table.c.request_number.in_(numbers)).with_for_update()).mappings():
                    if bool(old['rtgs_done']) != bool(done) or bool(old['rtgs_later']) != bool(later):
                        conn.execute(insert(activity_logs).values(user_name=edited_by, action='Updated RTGS status',
                            request_number=old['request_number'], details=json.dumps({'audit_version':1,
                                'message': prefix + old['request_number'],
                                'before': {'rtgs_done': bool(old['rtgs_done']), 'rtgs_later': bool(old['rtgs_later'])},
                                'after': {'rtgs_done': bool(done), 'rtgs_later': bool(later)}})))
            billtee_count = conn.execute(update(billtee_payments).where(billtee_payments.c.request_number.in_(billtee_numbers)).values(rtgs_later=bool(later), rtgs_done=bool(done))).rowcount if billtee_numbers else 0
            upi_count = conn.execute(update(upi_payments).where(
                upi_payments.c.request_number.in_(upi_numbers),
            ).values(rtgs_later=bool(later), rtgs_done=bool(done))).rowcount if upi_numbers else 0
            balance_count = conn.execute(update(balance_payments).where(
                balance_payments.c.request_number.in_(balance_numbers),
            ).values(rtgs_later=bool(later), rtgs_done=bool(done))).rowcount if balance_numbers else 0
            result = conn.execute(
                update(requests)
                .where(requests.c.request_number.in_(request_numbers))
                .values(rtgs_later=bool(later), rtgs_done=bool(done), updated_at=dt.datetime.now())
            )
        return result.rowcount + balance_count + upi_count + billtee_count

    def log_action(self, user_name, action, request_number="", details=""):
        """Append one immutable audit event."""
        with self.engine.begin() as conn:
            # Record mutations already append their exact snapshots atomically.
            if request_number and any(word in action.lower() for word in ('created', 'updated record', 'deleted record')):
                recent = conn.execute(select(activity_logs.c.details).where(
                    activity_logs.c.request_number == request_number,
                    activity_logs.c.user_name == user_name,
                    activity_logs.c.created_at >= dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(seconds=15),
                ).order_by(activity_logs.c.id.desc()).limit(1)).scalar_one_or_none()
                if recent and '"audit_version": 1' in recent:
                    return
            conn.execute(insert(activity_logs).values(
                user_name=user_name or "Unknown member",
                action=action,
                request_number=request_number or "",
                details=details or "",
            ))

    def activity_details(self, event):
        """Resolve legacy snapshots only when actor/time match; never use today's record."""
        from .audit_view import event_data
        data = event_data(event)
        if data.get('revision_id'):
            with self.engine.connect() as conn:
                snapshots = {r.id: json.loads(r.snapshot) for r in conn.execute(
                    select(record_revisions.c.id, record_revisions.c.snapshot).where(
                        record_revisions.c.request_number == event.get('request_number'),
                        record_revisions.c.id.in_([data['revision_id'], data.get('previous_revision_id')]),
                    ))}
            return {**event, 'details': json.dumps({**data,
                'after': snapshots.get(data['revision_id']),
                'before': snapshots.get(data.get('previous_revision_id'))}, default=str)}
        if data.get('audit_version') or not event.get('request_number'):
            return event
        timestamp = event.get('created_at')
        if not timestamp:
            return event
        with self.engine.connect() as conn:
            revisions = [dict(r) for r in conn.execute(select(record_revisions).where(
                record_revisions.c.request_number == event['request_number'],
                record_revisions.c.created_at <= timestamp,
            ).order_by(record_revisions.c.id.desc()).limit(3)).mappings()]
        if not revisions:
            return event
        latest = revisions[0]
        if latest.get('edited_by') != event.get('user_name') or abs((timestamp - latest['created_at']).total_seconds()) > 120:
            return event
        return {**event, 'details': json.dumps({'message': event.get('details', ''),
            'after': json.loads(latest['snapshot']),
            'before': json.loads(revisions[1]['snapshot']) if len(revisions) > 1 else None}, default=str)}

    def list_activity_logs(self, limit=500):
        """Return newest audit events first. Log rows are intentionally append-only."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(activity_logs).order_by(activity_logs.c.id.desc()).limit(limit)
            ).mappings()
            return [dict(row) for row in rows]

    def create_batch(self, mode, operator_name, operator_prompt, attachments, ai_draft=None, ai_summary="", model_name="gemini-3.1-flash-lite"):
        batch_id = f"BATCH-{uuid.uuid4().hex[:16].upper()}"
        created = dt.datetime.now()
        base_label = f"RTGS- Record-{created:%d/%m/%y}"
        with self.engine.begin() as conn:
            existing = conn.execute(select(func.count()).select_from(intake_batches).where(
                intake_batches.c.request_label.like(f"{base_label}%")
            )).scalar() or 0
            request_label = base_label if not existing else f"{base_label} ({existing + 1})"
            conn.execute(insert(intake_batches).values(
                batch_id=batch_id, mode=mode, operator_name=operator_name,
                operator_prompt=operator_prompt, ai_draft=json.dumps(ai_draft or [], default=str),
                ai_summary=ai_summary, model_name=model_name, request_label=request_label,
                dtr_workflow_status="Pending", updated_at=dt.datetime.now(),
            ))
            for attachment in attachments:
                conn.execute(insert(request_attachments).values(
                    batch_id=batch_id, filename=attachment["filename"],
                    mime_type=attachment["mime_type"], payload=attachment["data"],
                ))
        return batch_id

    def add_attachments(self, batch_id, attachments):
        with self.engine.begin() as conn:
            for attachment in attachments:
                conn.execute(insert(request_attachments).values(
                    batch_id=batch_id, filename=attachment["filename"],
                    mime_type=attachment.get("mime_type", ""), payload=attachment["data"],
                ))
        return len(attachments)

    def get_batch(self, batch_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(intake_batches).where(intake_batches.c.batch_id == batch_id)).mappings().first()
        return dict(row) if row else None

    def list_batches(self, dtr_status=None):
        query = select(intake_batches)
        if dtr_status:
            query = query.where(intake_batches.c.dtr_workflow_status == dtr_status)
        query = query.order_by(intake_batches.c.created_at.desc())
        with self.engine.connect() as conn:
            batches = [dict(row) for row in conn.execute(query).mappings()]
            for batch in batches:
                counts = conn.execute(
                    select(requests.c.report_scope, func.count())
                    .where(requests.c.batch_id == batch["batch_id"], requests.c.status != "Cancelled")
                    .group_by(requests.c.report_scope)
                ).all()
                batch["row_counts"] = dict(counts)
        return batches

    def get_batch_requests(self, batch_id, report_scope, include_cancelled=False):
        query = select(*REQUEST_METADATA_COLUMNS).where(
            requests.c.batch_id == batch_id, requests.c.report_scope == report_scope
        )
        if not include_cancelled:
            query = query.where(requests.c.status != "Cancelled")
        query = query.order_by(requests.c.id)
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    def set_batch_dtr_status(self, batch_id, status):
        with self.engine.begin() as conn:
            conn.execute(update(intake_batches).where(intake_batches.c.batch_id == batch_id).values(
                dtr_workflow_status=status, updated_at=dt.datetime.now(),
            ))

    def delete_batch(self, batch_id):
        """Permanent deletion. Call only after explicit user confirmation."""
        with self.engine.begin() as conn:
            conn.execute(delete(record_revisions).where(record_revisions.c.batch_id == batch_id))
            conn.execute(delete(request_attachments).where(request_attachments.c.batch_id == batch_id))
            conn.execute(delete(trip_notes).where(trip_notes.c.request_number.in_(
                select(requests.c.request_number).where(requests.c.batch_id == batch_id),
            )))
            deleted_rows = conn.execute(delete(requests).where(requests.c.batch_id == batch_id)).rowcount
            deleted_batch = conn.execute(delete(intake_batches).where(intake_batches.c.batch_id == batch_id)).rowcount
        return {"requests": deleted_rows, "batches": deleted_batch}

    def get_attachments(self, batch_id):
        """Load attachment bytes for AI extraction or explicit evidence use only."""
        if not batch_id:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(request_attachments).where(request_attachments.c.batch_id == batch_id)
                .order_by(request_attachments.c.id)
            ).mappings()
            return [dict(row) for row in rows]

    def list_attachment_metadata(self, batch_id):
        """List batch attachments without transferring their payloads."""
        if not batch_id:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(*ATTACHMENT_METADATA_COLUMNS)
                .where(request_attachments.c.batch_id == batch_id)
                .order_by(request_attachments.c.id)
            ).mappings()
            return [dict(row) for row in rows]

    def find_duplicate(self, trip_date, vehicle_number, invoice_number, amount):
        conditions = [requests.c.trip_date == trip_date, requests.c.vehicle_number == vehicle_number]
        if invoice_number:
            conditions.append(requests.c.invoice_number == invoice_number)
        else:
            conditions.append(requests.c.amount == amount)
        with self.engine.connect() as conn:
            return conn.execute(select(requests.c.request_number).where(*conditions).limit(1)).scalar()

    def list(self, start_date=None, end_date=None, status=None, include_archived=False, report_kind=None):
        query = select(*REQUEST_METADATA_COLUMNS)
        if start_date:
            query = query.where(requests.c.trip_date >= start_date)
        if end_date:
            query = query.where(requests.c.trip_date <= end_date)
        if status == "All active":
            query = query.where(requests.c.status != "Cancelled")
        elif status and status != "All":
            query = query.where(requests.c.status == status)
        if not include_archived:
            query = query.where(requests.c.is_archived.is_(False))
        if report_kind:
            query = query.where(requests.c.report_scope.in_([report_kind, "Both"]))
        query = query.order_by(requests.c.trip_date.desc(), requests.c.id.desc())
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    def dashboard_snapshot(self, include_payments=True, include_logs=False, *, _conn=None):
        """Fresh dashboard data using one connection, without time-based caching."""
        balances, upi, logs = {}, {}, []
        with (self.engine.connect() if _conn is None else nullcontext(_conn)) as conn:
            # Keep the row set fresh on every read, but transfer unchanged
            # PostgreSQL trip metadata only once for this shared store.
            if not hasattr(self, '_trip_snapshot'):
                from .versioned_snapshot import VersionedTripSnapshot
                self._trip_snapshot = VersionedTripSnapshot()
            rows = self._trip_snapshot.read(conn)
            if include_payments:
                from .payment_settlement import payment_records,annotate_queues
                settlements=[]
                query = union_all(
                    select(literal('balance').label('_kind'), *balance_payments.c),
                    select(literal('upi').label('_kind'), *upi_payments.c),
                    select(literal('settlement').label('_kind'), payment_records.c.id, payment_records.c.amount,
                           payment_records.c.snapshot, literal(False), literal(False), payment_records.c.user_name, payment_records.c.created_at),
                )
                for result in conn.execute(query).mappings():
                    payment = dict(result)
                    kind = payment.pop('_kind')
                    if kind == 'settlement':
                        settlements.append({'snapshot':payment['rtgs_data']})
                    else:
                        (balances if kind == 'balance' else upi)[payment['request_number']] = payment
            if include_logs:
                logs = [dict(row) for row in conn.execute(select(activity_logs).order_by(
                    activity_logs.c.id.desc()).limit(500)).mappings()]
            if include_payments:
                balances=annotate_queues(balances,settlements)
        return rows, balances, upi, logs

    def app_snapshot(self, *, include_payments, include_logs):
        """Load the app's snapshot and company catalog using one pool checkout."""
        with self.engine.connect() as conn:
            snapshot = self.dashboard_snapshot(
                include_payments=include_payments, include_logs=include_logs, _conn=conn,
            )
            companies = self.custom_company_names(_conn=conn)
        return snapshot, companies

    def repair_company_brands(self):
        """Normalize identifiable legacy business names, with reversible audit snapshots."""
        from .company_brands import company_brand_update
        repaired, unresolved = [], []
        with self.engine.begin() as conn:
            rows = conn.execute(select(requests.c.request_number, requests.c.company_name,
                requests.c.dtr_data, requests.c.report_scope).where(
                requests.c.is_archived.is_(False), requests.c.status != 'Cancelled',
                requests.c.report_scope != 'Expense',
            )).mappings().all()
            for row in rows:
                if not company_brand_update(row):
                    name = str(row.get('company_name') or '').lower().replace('-', '').replace(' ', '')
                    if 'saintgobain' in name and not any(b in name for b in ('gyproc', 'weber')):
                        unresolved.append(row['request_number'])
                    continue
                current = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                    requests.c.request_number == row['request_number'],
                ).with_for_update()).mappings().first()
                if not current or current['is_archived'] or current['status'] == 'Cancelled':
                    continue
                values = company_brand_update(current)
                if not values:
                    continue
                self._insert_revision(conn, row['request_number'], dict(current),
                    'before_company_business_normalization', 'system')
                saved_values = {**values, 'dtr_data': json.dumps(values['dtr_data'], default=str),
                                'updated_at': dt.datetime.now()}
                conn.execute(update(requests).where(requests.c.request_number == row['request_number']).values(**saved_values))
                self._insert_revision(conn, row['request_number'], {**dict(current), **saved_values},
                    'company_business_normalization', 'system')
                repaired.append(row['request_number'])
        return {'updated': repaired, 'needs_review': unresolved}

    def repair_saint_gobain_groups(self):
        """Assign old generic Saint Gobain trips once; leave DTR and evidence untouched."""
        from .saint_gobain_grouping import group_legacy_trips
        from .company_catalog import is_unresolved_saint_gobain

        with self.engine.begin() as conn:
            rows = [dict(row) for row in conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.is_archived.is_(False), requests.c.status != 'Cancelled',
                requests.c.report_scope != 'Expense',
            ).with_for_update()).mappings()]
            assignments = group_legacy_trips(rows)
            if not assignments:
                return {'updated': 0, 'gyproc': 0, 'weber': 0}
            targets = [row for row in rows if row['request_number'] in assignments]
            if len(targets) != len(assignments):
                raise ValueError('Saint Gobain grouping changed during selection')
            stamp = dt.datetime.now()
            before = []
            after = []
            changes = []
            logs = []
            counts = {'Saint Gobain - Gyproc': 0, 'Saint Gobain - Weber': 0}
            for row in targets:
                number = row['request_number']
                brand, reason = assignments[number]
                counts[brand] += 1
                common = {'request_number': number, 'batch_id': row.get('batch_id'),
                          'report_scope': row.get('report_scope') or 'DTR', 'edited_by': 'system'}
                before.append({**common, 'snapshot': self._revision_snapshot(row),
                               'change_source': 'before_sg_group_repair'})
                changed = {**row, 'company_name': brand, 'updated_at': stamp}
                after.append({**common, 'snapshot': self._revision_snapshot(changed),
                              'change_source': 'sg_group_repair'})
                changes.append({'target_number': number, 'new_company': brand, 'new_updated_at': stamp})
                logs.append({'user_name': 'System', 'action': 'Updated record',
                             'request_number': number,
                             'details': json.dumps({'source': 'sg_group_repair', 'reason': reason,
                                                    'before': row.get('company_name'), 'after': brand})})
            conn.execute(insert(record_revisions), before)
            result = conn.execute(update(requests).where(
                requests.c.request_number == bindparam('target_number')).values(
                company_name=bindparam('new_company'), updated_at=bindparam('new_updated_at')),
                changes)
            if result.rowcount != len(targets):
                raise ValueError('Saint Gobain grouping did not update every selected trip')
            conn.execute(insert(record_revisions), after)
            conn.execute(insert(activity_logs), logs)
            remaining = conn.execute(select(requests.c.request_number, requests.c.company_name,
                requests.c.dtr_data, requests.c.report_scope).where(
                requests.c.request_number.in_(assignments))).mappings().all()
            if len(remaining) != len(targets) or any(is_unresolved_saint_gobain(row) for row in remaining):
                raise ValueError('Saint Gobain grouping verification failed')
            return {'updated': len(targets), 'gyproc': counts['Saint Gobain - Gyproc'],
                    'weber': counts['Saint Gobain - Weber']}

    def repair_legacy_years(self):
        """User-authorized year-only repair; revisions retain original values."""
        from .legacy_year_repair import year_correction
        repaired, skipped = [], []
        with self.engine.begin() as conn:
            rows = conn.execute(select(*REQUEST_METADATA_COLUMNS).where(
                requests.c.trip_date < dt.date(2026,1,1), requests.c.is_archived.is_(False),
                requests.c.status != 'Cancelled',
            ).with_for_update()).mappings().all()
            for result in rows:
                row = dict(result)
                try:
                    values = year_correction(row)
                except (ValueError, TypeError):
                    skipped.append(row['request_number'])
                    continue
                self._insert_revision(conn,row['request_number'],row,'before_2026_year_repair','Sid')
                conn.execute(update(requests).where(requests.c.id==row['id']).values(
                    **self._clean_values(values),updated_at=dt.datetime.now()))
                self._insert_revision(conn,row['request_number'],{**row,**values},'2026_year_repair','Sid')
                repaired.append(row['request_number'])
            if repaired:
                conn.execute(insert(activity_logs).values(user_name='Sid',action='Corrected legacy record years',
                    details=f'{len(repaired)} active records moved to 2026; {len(skipped)} dates require review.'))
        return {'repaired':repaired,'skipped':skipped}

    def archive_before(self, cutoff):
        with self.engine.begin() as conn:
            result = conn.execute(
                update(requests)
                .where(requests.c.trip_date < cutoff, requests.c.is_archived.is_(False))
                .values(is_archived=True, updated_at=dt.datetime.now())
            )
        return result.rowcount


def rows_to_dtr(rows):
    records = []
    for i, row in enumerate(rows, 1):
        record = {column: "" for column in DTR_COLUMNS}
        record.update({
            "Sr No.": i, "Branch": row["branch"], "Compnay Name": row["company_name"],
            "Date": row["trip_date"], "Vehicle No.": row["vehicle_number"],
            "Vehicle Type": row["vehicle_type"], "Own/Outside Vehicle": row["ownership_type"],
            "From": row["from_location"], "Invoice No.": row["invoice_number"], "To": row["to_location"],
            "Revenue": row["revenue"], "Transporter Freight": row["transporter_freight"],
            "RTGS ADVANCE": row["rtgs_advance"], "Cash Adv.": row["cash_advance"], "UPI": row["upi"],
            "Diesel Qty": row["diesel_quantity"], "Diesel Adv.": row["diesel_advance"],
            "Total Adv.": row["total_advance"], "Balance Amt.": row["balance_amount"],
            "Payment": row["payment"], "Benificiary Name": row["beneficiary_name"],
            "Transporter Name": row["transporter_name"],
        })
        records.append(record)
    return pd.DataFrame(records, columns=DTR_COLUMNS)
