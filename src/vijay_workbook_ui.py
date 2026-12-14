"""Vijay's durable workbook editor and upload screen."""
from concurrent.futures import ThreadPoolExecutor
from html import escape
import logging
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st

from .number_format import format_inr
from .entry_duplicates import EntryDuplicateReview
from .entry_duplicate_ui import REVIEW_KEY, review_entry_duplicates
from .vijay_workbook import FIELDS, TRIP_UPLOAD_COLUMNS, prepare_upload_records, read_workbook


LOGGER = logging.getLogger(__name__)
STATE = 'vijay_workbook_draft'
PROCESSOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix='workbook-import')


@st.fragment(run_every=0.4)
def _processing(store, owner, job):
    future = job['future']
    if st.button('Cancel', icon=':material/close:', key='vijay_cancel_processing'):
        future.cancel()
        st.session_state.pop('vijay_workbook_job', None)
        st.rerun()
    if not future.done():
        return
    try:
        rows = future.result()
        draft = {'name': job['name'], 'size': job['size'], 'rows': rows,
                 'published': False, 'id': uuid4().hex}
        version = store.save_workbook_draft(owner, None, draft)
        st.session_state[STATE] = (version, draft)
    except Exception as exc:
        LOGGER.info('Workbook import failed with %s', type(exc).__name__)
        st.session_state['vijay_workbook_error'] = (
            str(exc) if isinstance(exc, ValueError) else 'Could not read or save this workbook. Check the file and try again.'
        )
    st.session_state.pop('vijay_workbook_job', None)
    st.rerun()


def _heading(title, description=''):
    st.markdown(
        '<div class="vw-heading"><div class="vw-kicker">BILLING OPERATIONS SUITE</div>'
        f'<h1>{title}</h1><p>{description}</p></div>',
        unsafe_allow_html=True,
    )


def _file_card(draft, processing=False):
    size = f'{draft["size"] / 1024**2:.2f} MB'
    detail = size if processing else f'{len(draft["rows"]):,} records &nbsp; • &nbsp; {size}'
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

    if STATE not in st.session_state:
        st.session_state[STATE] = store.load_workbook_draft(owner)
    _, draft = st.session_state[STATE]
    st.html(Path(__file__).with_name('vijay_workbook.css'))
    with st.container(key='vijay_workbook'):
        if draft is None:
            if count := st.session_state.pop('vijay_workbook_saved_count', None):
                st.success(f'{count:,} records saved in Records.')
            if job := st.session_state.get('vijay_workbook_job'):
                with st.container(key='vijay_processing'):
                    _heading('Processing Your <em>Invoice Sheet</em>',
                             'Reading the Excel file, extracting data and preparing your entries…')
                    _file_card({**job, 'rows': []}, processing=True)
                    st.markdown('<p class="vw-processing-label">Processing Entries…</p>'
                                '<progress class="vw-progress" aria-label="Processing entries"></progress>'
                                '<div class="vw-steps">✓ Reading File &nbsp; · &nbsp; <strong>Extracting Data</strong>'
                                ' &nbsp; · &nbsp; Preparing Entries &nbsp; · &nbsp; Finalising</div>',
                                unsafe_allow_html=True)
                    _processing(store, owner, job)
                return
            _heading('Upload Your <em>Bisleri</em> Invoice Sheet')
            st.markdown(
                '<div class="vw-art" aria-hidden="true"><div><b>X</b><span></span></div></div>'
                '<p class="vw-intro">Upload the invoice Excel sheet to scan, extract and<br>'
                'create trip entries for you automatically.</p>',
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
                def queue_upload():
                    if upload := st.session_state['vijay_workbook_upload']:
                        st.session_state['vijay_workbook_job'] = {
                            'name': upload.name, 'size': upload.size,
                            'future': PROCESSOR.submit(read_workbook, upload.name, upload.getvalue()),
                        }

                st.file_uploader('Upload Excel File', type=['xls', 'xlsx'],
                                 label_visibility='collapsed', key='vijay_workbook_upload', on_change=queue_upload)
                st.caption('XLS, XLSX  •  Up to 200MB')
            return

        rows = draft['rows']
        published = draft['published']
        _heading(
            'Sent to Records <span>✓</span>' if published else 'Import Complete <span>✓</span>',
            f'{draft.get("record_count", len(rows)):,} records have been sent to Records.' if published else
            f'All {len(rows):,} records from the Excel file have been processed and are ready for review.',
        )
        trip_upload = all(row.get('trip_upload') for row in rows)
        editor_key = f'vijay_grid_{draft["id"]}'
        base_key = f'{editor_key}_base'
        if base_key not in st.session_state:
            st.session_state[base_key] = [dict(row['cells']) for row in rows]

        def autosave():
            delta = st.session_state[editor_key]['edited_rows']
            baseline = st.session_state[base_key]
            updated = [
                {**row, 'cells': {**baseline[index], **{
                    field: str(value or '').strip() for field, value in delta.get(index, {}).items() if field in FIELDS
                }}}
                for index, row in enumerate(rows)
            ]
            try:
                save({**draft, 'rows': updated})
                st.session_state.pop('vijay_autosave_error', None)
            except Exception as exc:
                LOGGER.info('Workbook autosave failed with %s', type(exc).__name__)
                st.session_state['vijay_autosave_error'] = (
                    str(exc) if isinstance(exc, ValueError) else 'Autosave failed. Retry before closing this page.'
                )

        prepared, errors = [], []
        for index, row in enumerate(rows, 1):
            try:
                prepared.extend([make_payload(values) for values in prepare_upload_records(row)])
            except ValueError as exc:
                errors.append(f'Entry {index} ({row["source"]}) · {exc}')

        with st.container(key='vijay_file_bar'):
            info, processed, review, remove = st.columns([3, 1.2, 1.3, 2], vertical_alignment='center')
            with info:
                _file_card(draft)
            processed.markdown(f'<div class="vw-good">✓ &nbsp; {len(rows):,} Processed</div>', unsafe_allow_html=True)
            review.markdown(f'<div class="vw-review">✎ &nbsp; {len(errors):,} Needs Review</div>', unsafe_allow_html=True)
            if remove.button('Remove and Add New File', icon=':material/refresh:', width='stretch'):
                st.session_state['vijay_confirm_clear'] = True

        with st.container(key='vijay_grid_card'):
            label, autosaving, clear = st.columns([4, 1.1, 0.9], vertical_alignment='center')
            label.subheader(f'Extracted Entries ({len(rows):,})')
            if not published:
                label.caption('Review and edit the entries. Changes are saved as you finish each cell.')
                repairs = sum(record['report_scope'] == 'Expense' for record in prepared)
                if trip_upload and repairs:
                    label.caption(f'{repairs:,} repair and maintenance entries will be saved under Direct Expenses.')
            error = st.session_state.get('vijay_autosave_error')
            if not published:
                if error:
                    autosaving.button('Retry Autosave', on_click=autosave)
                else:
                    autosaving.markdown('<div class="vw-good">✓ &nbsp; Auto-Save On</div>', unsafe_allow_html=True)
                if clear.button('Clear All', icon=':material/delete:', width='stretch'):
                    st.session_state['vijay_confirm_clear'] = True
            if st.session_state.get('vijay_confirm_clear'):
                st.warning('Remove this workbook from New Entry?')
                yes, no = st.columns(2)
                if yes.button('Remove Workbook', type='primary'):
                    try:
                        save(None)
                    except Exception as exc:
                        st.error(str(exc) if isinstance(exc, ValueError) else 'Could not remove the workbook. Try again.')
                    else:
                        st.session_state.pop(base_key, None)
                        st.session_state.pop('vijay_autosave_error', None)
                        st.session_state.pop('vijay_confirm_clear', None)
                        st.rerun()
                if no.button('Keep Workbook'):
                    st.session_state.pop('vijay_confirm_clear', None)
                    st.rerun()
            if error:
                st.error(error)
            if errors:
                with st.expander(f'{len(errors):,} entries need review'):
                    st.text('\n'.join(errors))
            cells = [row['cells'] for row in rows] if published else st.session_state[base_key]
            columns = TRIP_UPLOAD_COLUMNS if trip_upload else [field for field in FIELDS if field != 'Sr. No.']
            frame = pd.DataFrame(cells, columns=list(columns)).fillna('')
            frame.index = range(1, len(frame) + 1)
            frame.index.name = 'Sr. No.'
            st.data_editor(frame, key=editor_key, height=390, width='stretch', disabled=published,
                           on_change=autosave if not published else None, hide_index=trip_upload,
                           column_config={**{
                               field: st.column_config.TextColumn(label)
                               for field, label in TRIP_UPLOAD_COLUMNS.items() if trip_upload
                           },
                               'Company Name': st.column_config.TextColumn(width=260),
                               'Revenue Freight': st.column_config.TextColumn('Revenue Freight (₹)', width=150),
                               'Record Type': st.column_config.SelectboxColumn(options=['Trip', 'Direct Expense', 'Expense']),
                               'Own / Outside': st.column_config.SelectboxColumn('Type', options=['Own', 'Outside']),
                           })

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
                    st.session_state.pop(base_key, None)
                    st.session_state['vijay_workbook_saved_count'] = len(payloads)
                    st.rerun()

            if send.button('Send to Records', icon=':material/database:', type='primary', width='stretch',
                           disabled=published or bool(errors) or bool(error)):
                publish(prepared, st.session_state[STATE][0], {})

    review = st.session_state.get(REVIEW_KEY)
    if review and 'version' in review:
        review_entry_duplicates(store, owner, lambda approved: publish(
            review['payloads'], review['version'], approved,
        ))
