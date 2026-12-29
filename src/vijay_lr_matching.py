"""Match invoice evidence to Vijay's trips and save it with the LR receipt."""
import datetime as dt
import hashlib
import json
from zoneinfo import ZoneInfo

from sqlalchemy import insert, select, update

from .dtr_dates import parse_dtr_date
from .invoice_numbers_v5 import invoice_identifier_tokens
from .request_store import REQUEST_METADATA_COLUMNS, activity_logs, request_attachments, requests
from .vehicle_normalization import canonical_vehicle_number

BATCH_ACTION = "Match LR upload"
MIME_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
MAX_BYTES = 12 * 1024 * 1024


def invoice_tokens(values):
    return {token for value in values for token in invoice_identifier_tokens(value)
            if len(token) >= 4 and any(char.isdigit() for char in token)}


def record_tokens(row):
    raw = json.loads(row.get("dtr_data") or "{}") if isinstance(row.get("dtr_data"), str) else row.get("dtr_data") or {}
    return invoice_tokens([row.get("invoice_number"), raw.get("Invoice No."), raw.get("LR No."),
                           *(value for key, value in raw.items() if key.startswith("Invoice No. "))])


class CandidateIndex:
    """Index identifiers once per upload; keep existing exact matching semantics."""
    def __init__(self, candidates):
        self.rows = tuple(candidates)
        self.by_identifier = {}
        for index, row in enumerate(self.rows):
            for token in record_tokens(row):
                self.by_identifier.setdefault(token, []).append(index)

    def eligible(self, identifiers):
        indices = set()
        for token in identifiers:
            indices.update(self.by_identifier.get(token, ()))
        return [self.rows[i] for i in sorted(indices)]


def match_trip(extracted, candidates):
    """Require an exact identifier. Use corroborating details to resolve duplicates."""
    index = candidates if isinstance(candidates, CandidateIndex) else CandidateIndex(candidates)
    matches = {}
    for item in extracted:
        identifiers = invoice_tokens([item.get("invoice_number"), item.get("lr_number"),
                                      *(item.get("invoice_numbers") or [])])
        if not identifiers:
            continue
        eligible = index.eligible(identifiers)
        vehicle = canonical_vehicle_number(item.get("vehicle_number"))
        if vehicle:
            eligible = [row for row in eligible if canonical_vehicle_number(row.get("vehicle_number")) == vehicle]
        if len(eligible) > 1 and (date := parse_dtr_date(item.get("date"))):
            eligible = [row for row in eligible if parse_dtr_date(row.get("trip_date")) == date]
        if len(eligible) != 1:
            return None, ("Multiple trips match this invoice. Review in Records." if eligible
                          else "No Vijay trip matches the invoice or LR number.")
        matches[eligible[0]["request_number"]] = eligible[0]
    if len(matches) == 1:
        return next(iter(matches.values())), ""
    return None, ("This file matches multiple trips. Split it into separate invoices and retry." if matches
                  else "No invoice or LR number could be read.")


def active_vijay_trips(store):
    # Matching does not need all business/payment metadata; the final save
    # always rechecks the current full record under its existing row lock.
    columns = (requests.c.request_number, requests.c.invoice_number,
               requests.c.dtr_data, requests.c.vehicle_number, requests.c.trip_date,
               requests.c.branch, requests.c.from_location, requests.c.to_location,
               requests.c.revenue)
    with store.engine.connect() as conn:
        rows = conn.execute(select(*columns).where(
            requests.c.created_by == "Vijay", requests.c.is_archived.is_(False),
            requests.c.status != "Cancelled", requests.c.report_scope.in_(("DTR", "Both")),
        )).mappings()
        candidates = []
        for row in rows:
            item = dict(row)
            raw = json.loads(item["dtr_data"] or "{}")
            item["dtr_data"] = json.dumps({key: value for key, value in raw.items()
                                           if key in ("Invoice No.", "LR No.") or key.startswith("Invoice No. ")})
            candidates.append(item)
        return candidates


def attachment_key(number):
    return "lr-" + hashlib.sha256(number.encode()).hexdigest()[:37]


def save_match(store, user, match, file):
    """Commit evidence and the existing receipt workflow in the same transaction."""
    if user != "Vijay":
        raise ValueError("Match LR is available only to Vijay.")
    payload = file["data"]
    digest = hashlib.sha256(payload).hexdigest()
    filename, mime = file["filename"][:255], file["mime_type"]
    number = match["request_number"]
    with store.engine.begin() as conn:
        row = conn.execute(select(*REQUEST_METADATA_COLUMNS, requests.c.source_image)
                           .where(requests.c.request_number == number).with_for_update()).mappings().first()
        if (not row or row["created_by"] != user or row["is_archived"]
                or row["status"] in (None, "Cancelled") or row["report_scope"] not in ("Both", "DTR")
                or record_tokens(row) != record_tokens(match)
                or row["vehicle_number"] != match["vehicle_number"] or row["trip_date"] != match["trip_date"]):
            raise ValueError("This trip changed during matching. Upload the invoice again.")
        data = json.loads(row["dtr_data"] or "{}")
        fingerprints = data.get("_lr_match_files", [])
        existing = row["source_image"]
        if not existing or digest not in fingerprints:
            values = {"updated_at": dt.datetime.now()}
            if not existing:
                values.update(source_image=payload, source_filename=filename, source_mime_type=mime)
            elif hashlib.sha256(existing).hexdigest() != digest:
                conn.execute(insert(request_attachments).values(
                    batch_id=attachment_key(number), filename=filename, mime_type=mime, payload=payload,
                ))
                data["_lr_match_extra"] = True
            data["_lr_match_files"] = list(dict.fromkeys([*fingerprints, digest]))
            values["dtr_data"] = json.dumps(data, default=str)
            conn.execute(update(requests).where(requests.c.request_number == number).values(**values))
            store._insert_revision(conn, number, {**row, **values}, "lr_invoice_matched", user)
        store.mark_invoice_received(number, user, _conn=conn)


def recent_uploads(store):
    with store.engine.connect() as conn:
        result = conn.execute(select(activity_logs.c.details).where(
            activity_logs.c.user_name == "Vijay", activity_logs.c.action == BATCH_ACTION,
        ).order_by(activity_logs.c.id.desc()).limit(10)).scalars()
        return [json.loads(details) for details in result]


def timestamp():
    return dt.datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p")
