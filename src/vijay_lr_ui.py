"""Vijay's invoice upload, progress, and matched-trip views."""
import html
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from pathlib import Path

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from .invoice_display import dtr_invoice_text
from .number_format import format_inr
from .vijay_lr_matching import (
    BATCH_ACTION, MAX_BYTES, MIME_TYPES, CandidateIndex, active_vijay_trips, match_trip,
    recent_uploads, save_match, timestamp,
)

JOB = "_vijay_lr_job"
RESULT = "_vijay_lr_result"
GENERATION = "_vijay_lr_upload_generation"
_SCAN_SLOTS = BoundedSemaphore(2)
CSS = Path(__file__).with_name("vijay_lr.css").read_text(encoding="utf-8")


def _icon(name):
    return f'<span class="lr-icon material-symbols-rounded" aria-hidden="true">{name}</span>'


def _banner(icon, title, details):
    st.markdown(f'<div class="lr-banner">{_icon(icon)}<h2>{title}</h2><p>{details}</p></div>',
                unsafe_allow_html=True)


def _stats(items):
    st.markdown('<div class="lr-stats">' + ''.join(
        f'<div>{_icon(icon)}<span><strong>{value}</strong><small>{label}</small></span></div>'
        for icon, value, label in items
    ) + '</div>', unsafe_allow_html=True)


def _file_payload(upload):
    mime = MIME_TYPES.get(Path(upload.name).suffix.lower())
    if not mime or not 0 < upload.size <= MAX_BYTES:
        raise ValueError("Choose a PDF, JPG, or PNG no larger than 12 MB.")
    payload = upload.getvalue()
    signatures = {"application/pdf": b"%PDF-", "image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}
    if not payload.startswith(signatures[mime]):
        raise ValueError(f"{upload.name} is not a readable {mime.split('/')[1].upper()} file.")
    return {"filename": upload.name, "mime_type": mime, "data": payload}


def _scan(file, extract, api_key, model):
    # Gemini calls are independent, and no database connection or Streamlit
    # session state is held by the OCR workers. Bound concurrency across jobs.
    try:
        with _SCAN_SLOTS:
            extraction, _ = extract(
                api_key, "ENTRY",
                "Read the exact printed invoice and LR identifiers, vehicle and date for each invoice in this file. "
                "Keep separate invoices in separate rows. Leave unreadable fields blank. Never guess identifiers.",
                [file], model, high_detail=True,
            )
        return [row.model_dump() for row in extraction.rows], None
    except Exception:
        return None, "Could not read this invoice. Check the file and try again."


def _save_result(store, job, file, scan):
    result = {"filename": file["filename"]}
    extracted, error = scan
    try:
        if error:
            result["reason"] = error
        else:
            match, reason = match_trip(extracted, job["candidate_index"])
            if match:
                # Keep transactional writes and the existing row/identity
                # checks ordered on the script thread. Never race two saves.
                save_match(store, "Vijay", match, file)
                raw = json.loads(match.get("dtr_data") or "{}")
                result.update({
                    "record": match["request_number"], "Branch": match["branch"],
                    "Trip Date": match["trip_date"].strftime("%d %b %Y"), "Vehicle No.": match["vehicle_number"],
                    "LR No.": dtr_invoice_text(raw.get("LR No.")),
                    "Invoice No.": dtr_invoice_text(match.get("invoice_number") or raw.get("Invoice No.")),
                    "From – To": f'{match["from_location"] or "—"} → {match["to_location"] or "—"}',
                    "Revenue (₹)": format_inr(match.get("revenue") or 0),
                })
            else:
                result["reason"] = reason
    except ValueError as exc:
        result["reason"] = str(exc) if str(exc).startswith("This trip changed") else "Could not read or match this invoice."
    except SQLAlchemyError:
        result["reason"] = "The invoice save could not be confirmed. Retry the upload."
    except Exception:
        result["reason"] = "Could not read this invoice. Check the file and try again."
    job["results"].append(result)


def _process(store, job, extract, api_key, model):
    if "candidate_index" not in job:
        job["candidate_index"] = CandidateIndex(job.pop("candidates"))
    start = len(job["results"])
    files = job["files"][start:start + 2]
    if not files:
        return
    # Read up to two invoices in parallel; finish both scans before ordered
    # saves. A failed scan is isolated and does not cancel its partner.
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="match-lr") as pool:
        futures = [pool.submit(_scan, file, extract, api_key, model) for file in files]
        for offset, (file, future) in enumerate(zip(files, futures)):
            _save_result(store, job, file, future.result())
            # Release our reference to completed evidence; retain file count
            # and name for progress/history only.
            job["files"][start + offset] = {"filename": file["filename"]}


def _matched(batch):
    return sum("record" in result for result in batch["results"])


def _finish(store, job, cancelled=False):
    batch = {"id": job["id"], "started": job["started"], "finished": timestamp(),
             "total": len(job["files"]), "results": job["results"], "cancelled": cancelled}
    try:
        store.log_action("Vijay", BATCH_ACTION, details=json.dumps(batch, ensure_ascii=False))
    except SQLAlchemyError:
        batch["history_error"] = True
    st.session_state[RESULT] = batch
    st.session_state.pop(JOB, None)
    st.session_state.pop("_vijay_lr_history", None)
    st.session_state[GENERATION] = st.session_state.get(GENERATION, 0) + 1
    st.rerun()


def _details(batch):
    matches = {result["record"]: result for result in batch["results"] if "record" in result}
    if matches:
        columns = ("Branch", "Trip Date", "Vehicle No.", "LR No.", "Invoice No.", "From – To", "Revenue (₹)")
        heading = ''.join(f"<th>{name}</th>" for name in ("#", *columns, "LR Status"))
        rows = ''.join(
            f'<tr><td>{index}</td>' + ''.join(f'<td>{html.escape(str(result.get(key, "") or "—"))}</td>' for key in columns)
            + '<td><span class="lr-pill lr-ok">✓ LR Received</span></td></tr>'
            for index, result in enumerate(matches.values(), 1)
        )
        with st.container(key="lr_matched_table"):
            st.markdown(f'<div class="lr-section-heading">{_icon("local_shipping")}'
                        f'<div><h3>Matched Trips ({len(matches)})</h3>'
                        '<p>Trips that were matched and marked as LR Received.</p></div></div>'
                        f'<div class="lr-table-scroll"><table class="lr-table"><thead><tr>{heading}</tr></thead>'
                        f'<tbody>{rows}</tbody></table></div>', unsafe_allow_html=True)
    unsuccessful = [item for item in batch["results"] if "record" not in item]
    if unsuccessful:
        with st.expander(f"Unmatched invoices ({len(unsuccessful)})", expanded=True):
            for result in unsuccessful:
                st.text(f'{result["filename"]} · {result["reason"]}')
    if batch["cancelled"]:
        st.caption(f'{batch["total"] - len(batch["results"])} invoices were skipped after cancellation.')


@st.dialog("Upload details", width="large")
def _upload_details(batch):
    st.caption(batch["started"])
    _details(batch)


def _history(store, job=None):
    if "_vijay_lr_history" not in st.session_state:
        try:
            st.session_state["_vijay_lr_history"] = recent_uploads(store)
        except SQLAlchemyError:
            st.warning("Recent uploads are temporarily unavailable.")
            return
    history = st.session_state["_vijay_lr_history"]
    with st.container(key="lr_recent"):
        st.markdown(f'<div class="lr-section-heading">{_icon("history")}<h3>Recent Uploads</h3></div>',
                    unsafe_allow_html=True)
        if not history and not job:
            st.caption("Completed uploads will appear here.")
            return
        labels = ("Upload Time", "Files", "Matched", "Status", "Actions")
        widths = [2.1, 1, 0.9, 2.2, 1.2]
        with st.container(key="lr_history_head"):
            for col, label in zip(st.columns(widths), labels):
                col.markdown(f"**{label}**")
        batches = ([{"id": job["id"], "started": job["started"], "total": len(job["files"]),
                     "results": job["results"], "processing": True}] if job else []) + history
        for batch in batches:
            matched, total = _matched(batch), batch["total"]
            cols = st.columns(widths, vertical_alignment="center")
            cols[0].text(batch["started"])
            cols[1].text(f"{total} invoices")
            cols[2].markdown(f"**{matched} / {total}**")
            if batch.get("processing"):
                status, style = f'Processing ({total - len(batch["results"])} remaining)', "lr-active"
            elif batch.get("cancelled"):
                status, style = "Cancelled", "lr-warn"
            elif matched < total:
                status, style = f"Completed ({total - matched} unmatched)", "lr-warn"
            else:
                status, style = "✓ Completed", "lr-ok"
            cols[3].markdown(f'<span class="lr-pill {style}">{status}</span>', unsafe_allow_html=True)
            if not batch.get("processing") and cols[4].button(
                "View Details", key=f'lr_details_{batch["id"]}', icon=":material/visibility:",
            ):
                _upload_details(batch)


def render_match_lr(store, extract, api_key, model):
    @st.fragment(run_every=0.7 if st.session_state.get(JOB) else None)
    def panel():
        st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)
        with st.container(key="match_lr"):
            st.markdown(f'<div class="lr-heading">{_icon("link")}<div><h1>Match LR</h1>'
                        '<p>Upload invoices to match existing trips and mark LR as <strong>Received</strong>.</p>'
                        '</div></div>', unsafe_allow_html=True)
            if job := st.session_state.get(JOB):
                total, matched, processed = len(job["files"]), _matched(job), len(job["results"])
                if processed == total:
                    _finish(store, job)
                with st.container(key="lr_processing"):
                    _banner("description", "Matching Invoices with Trip Records",
                            "OneShot is reading your invoices and matching them to saved trips.")
                    st.markdown(f'<div class="lr-progress-label"><strong>{matched} / {total}</strong> '
                                f'Invoices Matched <span>{round(100 * matched / total)}%</span></div>',
                                unsafe_allow_html=True)
                    st.progress(matched / total)
                    _stats([("description", total, "Invoices uploaded"), ("check_circle", matched, "Matched (LR marked)"),
                            ("progress_activity", total - processed, "Processing")])
                    if st.button("Cancel Matching", icon=":material/stop:", key="lr_cancel"):
                        _finish(store, job, cancelled=True)
                _history(store, job)
                _process(store, job, extract, api_key, model)
            elif batch := st.session_state.get(RESULT):
                matched, total = _matched(batch), batch["total"]
                with st.container(key="lr_completed"):
                    title = "Matching Cancelled" if batch["cancelled"] else "Matching Completed"
                    _banner("task", title, f'{matched} of {total} invoices matched. '
                            f'{len({item["record"] for item in batch["results"] if "record" in item})} trips marked LR Received.')
                    _stats([("description", total, "Invoices uploaded"), ("check_circle", f"{matched} / {total}", "Matched"),
                            ("calendar_month", batch["finished"], "Completed on")])
                    if st.button("Upload More Invoices", icon=":material/upload:", key="lr_upload_more"):
                        st.session_state.pop(RESULT, None)
                        st.rerun()
                if batch.get("history_error"):
                    st.warning("These results are available in this session. Upload history could not be saved.")
                _details(batch)
                _history(store)
            else:
                with st.container(key="lr_upload_card"):
                    with st.container(key="lr_dropzone"):
                        _banner("cloud_upload", "Upload Invoices", "Select invoice files to match with existing trip records.")
                        uploads = st.file_uploader("Choose Files", type=["pdf", "jpg", "jpeg", "png"],
                                                   accept_multiple_files=True, label_visibility="collapsed",
                                                   key=f'lr_upload_{st.session_state.get(GENERATION, 0)}')
                        st.caption("Supports PDF, JPG, PNG  |  Multiple files allowed")
                        if uploads and st.button("Match Invoices", type="primary", key="lr_start", icon=":material/link:"):
                            if not api_key:
                                st.error("Invoice matching is unavailable until Gemini is configured.")
                            elif len(uploads) > 100 or sum(file.size for file in uploads) > 120 * 1024 * 1024:
                                st.error("Choose up to 100 invoices and 120 MB per upload.")
                            else:
                                try:
                                    files = [_file_payload(file) for file in uploads]
                                    candidates = active_vijay_trips(store)
                                except ValueError as exc:
                                    st.error(str(exc))
                                except SQLAlchemyError:
                                    st.error("Could not load Vijay’s trips. Try again shortly.")
                                else:
                                    st.session_state[JOB] = {"id": uuid.uuid4().hex, "started": timestamp(),
                                                             "files": files, "candidates": candidates, "results": []}
                                    st.query_params["oneshot_tab"] = "Additional Payment"
                                    st.rerun()
                _history(store)

    panel()
