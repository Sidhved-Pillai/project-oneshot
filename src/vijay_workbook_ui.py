"""Vijay's workbook upload and read-only preview."""
from html import escape
import logging
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st

from .number_format import format_inr
from .report_design import REPORT_TABLE_CSS, pnl_table_html
from .entry_duplicates import EntryDuplicateReview
from .entry_duplicate_ui import REVIEW_KEY, review_entry_duplicates
from .vijay_workbook import FIELDS, TRIP_UPLOAD_COLUMNS, prepare_upload_records, read_workbook
from .killbill_link import resolve_links, relevant, needs_attention, LINK_STATUS, LINK_REASON


LOGGER = logging.getLogger(__name__)
STATE = 'vijay_workbook_draft'
def _heading(title, description=''):
    st.markdown(
        '<div class="vw-heading"><div class="vw-kicker">BILLING OPERATIONS SUITE</div>'
        f'<h1>{title}</h1><p>{description}</p></div>',
        unsafe_allow_html=True,
    )


def _file_card(draft):
    size = f'{draft["size"] / 1024**2:.2f} MB'
    detail = f'{len(draft["rows"]):,} records &nbsp; • &nbsp; {size}'
    st.markdown(
        '<div class="vw-file"><span class="vw-file-icon">X</span><div>'
        f'<strong>{escape(draft["name"])}</strong><br>'
        f'<small>{detail}</small>'
        '</div></div>',
        unsafe_allow_html=True,
    )


@st.fragment
def render_workbook(store, owner, make_payload):
    if owner != 'Vijay':
        return

    def save(draft, records=None, *, review_approved=None):
        version, _ = st.session_state[STATE]
        if review_approved is None:
            updated = store.save_workbook_draft(owner, version, draft, records)
        else:
            updated = store.save_workbook_draft(owner, version, draft, records, review_approved=review_approved)
        st.session_state[STATE] = (updated, draft)
        st.session_state.pop("vijay_prepared_workbook", None)

    if STATE not in st.session_state:
        st.session_state[STATE] = store.load_workbook_draft(owner)
    _, draft = st.session_state[STATE]
    st.html(Path(__file__).with_name('vijay_workbook.css'))
    with st.container(key='vijay_workbook'):
        if draft is None:
            if count := st.session_state.pop('vijay_workbook_saved_count', None):
                st.toast(f'{count:,} records saved in Records.', icon='✅', duration=5)
            _heading('Upload Your <em>Bisleri</em> Invoice Sheet')
            st.markdown(
                '<div class="vw-art" aria-hidden="true"><div><b>X</b><span></span></div></div>'
                '<p class="vw-intro">Upload trip entries for any month from January 2026 onward.</p>',
                unsafe_allow_html=True,
            )
            if error := st.session_state.pop('vijay_workbook_error', None):
                st.error(error)
            with st.container(key='vijay_drop'):
                st.markdown(
                    '<div class="vw-upload-icon" aria-hidden="true">☁</div><h2>Upload Excel File</h2>'
                    '<p class="vw-intro">Drag &amp; drop your Excel file here or click to browse</p>',
                    unsafe_allow_html=True,
                )
                def load_upload():
                    upload = st.session_state['vijay_workbook_upload']
                    if upload is None:
                        return
                    try:
                        rows = read_workbook(upload.name, upload.getvalue())
                        save({'name': upload.name, 'size': upload.size, 'rows': rows,
                              'published': False, 'id': uuid4().hex})
                    except Exception as exc:
                        LOGGER.info('Workbook import failed with %s', type(exc).__name__)
                        st.session_state['vijay_workbook_error'] = (
                            str(exc) if isinstance(exc, ValueError)
                            else 'Could not read or save this workbook. Check the file and try again.'
                        )

                st.file_uploader('Upload Excel File', type=['xls', 'xlsx'],
                                 label_visibility='collapsed', key='vijay_workbook_upload', on_change=load_upload)
                st.caption('XLS, XLSX  •  Up to 200MB')
            return

        rows = draft['rows']
        published = draft['published']
        _heading(
            'Sent to Records <span>✓</span>' if published else 'Workbook Preview',
            f'{draft.get("record_count", len(rows)):,} records have been sent to Records.' if published else
            '',
        )
        trip_upload = all(row.get('trip_upload') for row in rows)
        version = st.session_state[STATE][0]
        cached = st.session_state.get('vijay_prepared_workbook')
        if cached is None or cached[0] != version:
            prepared, error = [], ''
            for row in rows:
                try:
                    prepared.extend(make_payload(values) for values in prepare_upload_records(row))
                except ValueError as exc:
                    error = f'{row["source"]} · {exc}'
                    prepared.clear()
                    break
            if not error:
                resolve_links(prepared)
            st.session_state['vijay_prepared_workbook'] = (version, prepared, error)
        else:
            _, prepared, error = cached

        with st.container(key='vijay_file_bar'):
            info, processed, remove = st.columns([3, 1.3, 2], vertical_alignment='center')
            with info:
                _file_card(draft)
            processed.markdown(f'<div class="vw-good">✓ &nbsp; {len(rows):,} Processed</div>', unsafe_allow_html=True)
            if remove.button('Remove and Add New File', icon=':material/refresh:', width='stretch'):
                st.session_state['vijay_confirm_clear'] = True

        with st.container(key='vijay_grid_card'):
            st.subheader(f'Extracted Entries ({len(rows):,})')
            if st.session_state.get('vijay_confirm_clear'):
                st.warning('Remove this workbook from New Entry?')
                yes, no = st.columns(2)
                if yes.button('Remove Workbook', type='primary'):
                    try:
                        save(None)
                    except Exception as exc:
                        st.error(str(exc) if isinstance(exc, ValueError) else 'Could not remove the workbook. Try again.')
                    else:
                        st.session_state.pop('vijay_confirm_clear', None)
                        st.rerun()
                if no.button('Keep Workbook'):
                    st.session_state.pop('vijay_confirm_clear', None)
                    st.rerun()
            if error:
                st.error(f'{error} Replace the workbook after correcting the cell.')
            columns = TRIP_UPLOAD_COLUMNS if trip_upload else FIELDS
            frame = pd.DataFrame([row['cells'] for row in rows], columns=list(columns)).fillna('')
            if trip_upload:
                frame = frame.rename(columns=TRIP_UPLOAD_COLUMNS)
            trip_records = [record for record in prepared if relevant(record)]
            if trip_upload and len(trip_records) == len(frame):
                ids = [row["cells"].get("Document ID", "") for row in rows]
                frame["Document ID"] = ids
                frame["Invoice Evidence"] = ["Needs Attention" if needs_attention(record) else "Matched"
                                             for record in trip_records]
                attention = sum(needs_attention(record) for record in trip_records)
                st.caption(f"{len(trip_records)-attention:,} invoices matched · {attention:,} need attention")
                if attention:
                    st.warning("Needs Attention rows can still be saved. Use Match LR for missing or conflicting invoices.")
                    if st.button("Retry invoice matching", key="retry_killbill_matches"):
                        st.session_state.pop("vijay_prepared_workbook", None)
                        st.rerun()
            st.html(f'<style>{REPORT_TABLE_CSS}</style>{pnl_table_html(frame, "Workbook preview")}')

        if error:
            return

        revenue = sum(record.get('revenue', 0) for record in prepared)
        expense = sum(record.get('amount', 0) for record in prepared)
        with st.container(key='vijay_summary'):
            title, income, costs, profit, send = st.columns([1.5, 1, 1, 1, 1.4], vertical_alignment='center')
            title.markdown(f'**Summary ({len(rows):,} Records)**')
            for slot, label, value in (
                (income, 'Total Revenue', revenue), (costs, 'Total Expense', expense),
                (profit, 'Total Profit / Loss', revenue - expense),
            ):
                slot.markdown(f'<div class="vw-total"><small>{label}</small><strong>{format_inr(value)}</strong></div>',
                              unsafe_allow_html=True)
            def publish(payloads, version, approved):
                if st.session_state[STATE][0] != version:
                    st.error('The workbook changed. Close this review and send the workbook again.')
                    return
                try:
                    with st.spinner('Saving to Records…'):
                        save(None, payloads, review_approved=approved)
                except EntryDuplicateReview as exc:
                    st.session_state[REVIEW_KEY] = {
                        'user': owner, 'payloads': payloads, 'groups': exc.groups, 'version': version,
                    }
                    st.rerun()
                except Exception as exc:
                    LOGGER.info('Workbook publish failed with %s', type(exc).__name__)
                    st.error(str(exc) if isinstance(exc, ValueError) else 'Could not send the workbook. Try again.')
                else:
                    st.session_state.pop(REVIEW_KEY, None)
                    st.session_state['vijay_workbook_saved_count'] = len(payloads)
                    st.rerun()

            if send.button('Send to Records', icon=':material/database:', type='primary', width='stretch',
                           disabled=published):
                publish(prepared, st.session_state[STATE][0], {})

    review = st.session_state.get(REVIEW_KEY)
    if review and 'version' in review:
        review_entry_duplicates(store, owner, lambda approved: publish(
            review['payloads'], review['version'], approved,
        ))
