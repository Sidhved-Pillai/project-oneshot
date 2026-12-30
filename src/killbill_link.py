"""Resolve KillBill references without scanning or downloading invoice bytes."""
from collections import Counter
import datetime as dt
import json
from pathlib import PurePath
from zoneinfo import ZoneInfo

from .dtr_dates import parse_dtr_date
from .invoice_archive import ArchiveError, REFERENCE, configured_client
from .vehicle_normalization import canonical_vehicle_number

DOCUMENT = "_killbill_document_id"
LINK_STATUS = "_killbill_link_status"
LINK_REASON = "_killbill_link_reason"
LINK_HASH = "_killbill_stored_sha256"


def _data(row):
    val = row.get("dtr_data") or {}
    return dict(json.loads(val) if isinstance(val, str) else val)


def relevant(row):
    raw = _data(row)
    return row.get("created_by") == "Vijay" and row.get("report_scope") != "Expense" and (
        raw.get("_vijay_trip_upload") or DOCUMENT in raw
    )


def reference(row):
    return str(_data(row).get(DOCUMENT) or "").strip()


def _unlinked(row, raw, reason):
    raw[LINK_STATUS] = "needs_attention"
    raw[LINK_REASON] = reason
    raw.pop(LINK_HASH, None)
    row["dtr_data"] = raw
    row["source_filename"] = ""
    row["source_mime_type"] = ""


def resolve_links(records, client=None, unavailable=False):
    """Batch metadata only. Corrected invoice number is not the identity.

    Date and vehicle independently corroborate the OCR association. A change
    to either is handled by manual evidence review rather than a guessed link.
    A duplicated reference in a workbook never attaches to either row.
    """
    eligible = [record for record in records if relevant(record)]
    counts = Counter(reference(row) for row in eligible)
    refs = [ref for ref, count in counts.items() if count == 1 and REFERENCE.fullmatch(ref)]
    documents = {}
    if refs:
        try:
            if client is None and not unavailable:
                client = configured_client()
            if not client:
                unavailable = True
            else:
                documents = client.resolve(refs)
        except (ArchiveError, ValueError, TypeError, KeyError):
            unavailable = True
    for row in eligible:
        raw = _data(row)
        ref = reference(row)
        if not REFERENCE.fullmatch(ref):
            _unlinked(row, raw, "Missing or invalid KillBill Document ID.")
            continue
        if counts[ref] != 1:
            _unlinked(row, raw, "Document ID appears more than once in this workbook.")
            continue
        doc = documents.get(ref)
        if unavailable or not doc:
            _unlinked(row, raw, "Archive unavailable; retry or use Match LR." if unavailable else "Invoice not found in KillBill archive.")
            continue
        vehicle = canonical_vehicle_number(doc.get("vehicle_number"))
        date = parse_dtr_date(doc.get("invoice_date"))
        if not vehicle or not date or vehicle != canonical_vehicle_number(row.get("vehicle_number")) or date != parse_dtr_date(row.get("trip_date")):
            _unlinked(row, raw, "Archived invoice date or vehicle differs; review the original.")
            continue
        if not doc.get("filename") or doc.get("mime_type") not in ("image/jpeg", "image/png", "application/pdf") or not doc.get("stored_sha256"):
            _unlinked(row, raw, "Archived invoice metadata is incomplete.")
            continue
        raw[LINK_STATUS] = "linked"
        raw.pop(LINK_REASON, None)
        raw[LINK_HASH] = doc["stored_sha256"]
        row.update(dtr_data=raw, source_filename=PurePath(doc["filename"]).name[:255], source_mime_type=doc["mime_type"])
    return records


def mark_link_received(row):
    """Preserve the same reversible receipt fields as the manual Match LR path."""
    raw = _data(row)
    if raw.get(LINK_STATUS) != "linked":
        return False
    raw["_hard_copy_previous"] = {key: raw[key] for key in ("LR Status", "Received Date") if key in raw}
    raw.update({"LR Status": "Received", "Received Date": dt.datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
                "_hard_copy_received_by": "Vijay"})
    row["dtr_data"] = raw
    return True


def reject_previously_used(records, used):
    """Called under the existing workbook publish lock, before insertion."""
    for row in records:
        if relevant(row) and reference(row) in used:
            raw = _data(row)
            _unlinked(row, raw, "Document ID is already linked to another active trip.")


def needs_attention(row, raw=None):
    raw = _data(row) if raw is None else raw
    return (raw.get(LINK_STATUS) == "needs_attention" and not row.get("source_filename")
            and not row.get("source_mime_type"))


def lazy_evidence(row, primary, client=None):
    """Read only when an authorized existing record view opens its evidence."""
    if primary and primary.get("source_image"):
        return primary
    raw = _data(row)
    if raw.get(LINK_STATUS) != "linked":
        return primary
    ref = reference(row)
    if not REFERENCE.fullmatch(ref):
        raise ArchiveError("Invalid archived invoice reference.")
    client = client or configured_client()
    if not client:
        raise ArchiveError("Invoice archive is unavailable.")
    doc = client.resolve([ref]).get(ref)
    if not doc or doc.get("stored_sha256") != raw.get(LINK_HASH):
        raise ArchiveError("Archived invoice reference could not be verified.")
    payload = client.download(doc)
    return {"source_image": payload, "source_filename": row.get("source_filename"),
            "source_mime_type": row.get("source_mime_type")}
