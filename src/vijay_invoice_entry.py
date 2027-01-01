"""New Entry invoice upload, cancellable processing, and editable review."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy.exc import SQLAlchemyError

from .branch_names import canonical_branch
from .entry_duplicates import trip_data
from .dtr_dates import parse_dtr_date
from .vijay_locations import is_short_location
from .number_format import format_inr
from .vehicle_normalization import canonical_vehicle_number
from .vijay_freight import saved_customers
from .vijay_invoice_batch import (
    FIELDS, InvoiceScanReview, invoice_conflicts, invoice_number_issue, save_invoice_batch,
    scan_invoice, source_document_id,
)
from .vijay_invoice_draft import (
    DraftChanged, checkpoint_invoice_draft, clear_invoice_draft, load_invoice_draft,
)
from .vijay_lr_ui import _file_payload
from .vijay_workbook import prepare_row

_review_table = components.declare_component(
    'vijay_invoice_review', path=str(Path(__file__).with_name('vijay_invoice_review_component')),
)

STATE = 'vijay_invoice_batch'
NUMERIC = {'Case', 'Jar', 'Revenue Freight'}
REQUIRED = ('Date', 'Invoice Number', 'Vehicle Number', 'From', 'To', 'Customer Name',
            'Branch', 'Own / Outside', 'Revenue Freight', 'Case', 'Jar')


@st.cache_resource
def scanner_pool():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix='vijay-invoice')


def reset_batch():
    st.session_state['vi_draft_loaded'] = True
    batch = st.session_state.pop(STATE, None)
    if batch:
        for future in batch.get('futures', {}).values():
            future.cancel()
        if batch.get('future'):
            batch['future'].cancel()
    st.session_state['vijay_invoice_upload_version'] = uuid4().hex


def discard_batch(store, batch):
    try:
        with store.engine.begin() as conn:
            clear_invoice_draft(conn, batch['draft_version'])
    except DraftChanged as exc:
        st.error(str(exc))
        return False
    except SQLAlchemyError:
        st.error('Could not remove the saved draft. Try again.')
        return False
    reset_batch()
    return True


def heading(title, description, badge=''):
    st.html(f'<div class="vi-hero"><div class="vi-art" aria-hidden="true"><i></i>'
            f'<b>Bisleri</b><span class="vi-front">INVOICE</span>{badge}</div><h1>{title}</h1><p>{description}</p></div>')


@st.dialog('Edit Trip')
def edit_trip(store, batch, index, branches, issue=""):
    item = batch['items'][index]
    st.html('<span class="vi-edit-dialog" hidden></span>')
    issue = item.get('error') or issue
    if issue:
        st.warning(issue)
    file = item['file']
    st.download_button('Download source invoice', file['data'], file['filename'],
                       mime=file['mime_type'], on_click='ignore')
    if file['mime_type'].startswith('image/'):
        with st.expander('View source image'):
            st.image(file['data'])
    with st.form('vijay_invoice_edit'):
        cells = item['cells']
        columns = st.columns(2)
        values = {}
        for field_index, label in enumerate(FIELDS):
            column = columns[field_index % 2]
            value = cells.get(label)
            display_label = 'Freight Charge (₹)' if label == 'Revenue Freight' else label
            if label in NUMERIC:
                values[label] = column.number_input(display_label, min_value=0.0,
                                                    value=float(value) if value not in ('', None) else None)
            elif label in {'Branch', 'Own / Outside'}:
                options = branches if label == 'Branch' else ('Own', 'Outside')
                values[label] = column.selectbox(label, options, index=options.index(value) if value in options else None)
            else:
                values[label] = column.text_input(label, str(value or '')).strip()
        save = st.form_submit_button('Save Changes', type='primary')
    if save:
        try:
            validated_cells(values)
            updated = list(batch['items'])
            updated[index] = {'file': file, 'cells': values}
            checkpoint_invoice_draft(store, batch, updated)
        except ValueError as exc:
            st.error(str(exc))
        except SQLAlchemyError:
            st.error('Could not save your changes. Try again before leaving this popup.')
        else:
            st.rerun()


def validated_cells(cells):
    missing = [label for label in REQUIRED if cells.get(label) in (None, '')]
    if missing:
        raise ValueError('Complete ' + ', '.join(missing) + '.')
    if issue := invoice_number_issue(cells['Invoice Number']):
        raise ValueError(issue)
    if not all(is_short_location(cells[label]) for label in ('From', 'To')):
        raise ValueError('Enter one short locality in From and one in To, for example Bhiwandi or Vasai West.')
    if not canonical_vehicle_number(cells['Vehicle Number']):
        raise ValueError('Enter a valid vehicle number.')
    return prepare_row({'cells': {**cells, 'Record Type': 'Trip', 'Company Name': 'Bisleri',
                                  'Case': cells.get('Case') or '', 'Jar': cells.get('Jar') or ''},
                        'trip_upload': True})


def batch_stats(items):
    st.html('<div class="vi-batch-stats">' + ''.join(
        f'<div><span class="vi-stat-icon {tone}" aria-hidden="true">{icon}</span>'
        f'<div><strong>{value}</strong><span>{label}</span></div></div>'
        for icon, tone, value, label in items
    ) + '</div>')


@st.fragment(run_every=0.8)
def processing(store, batch, extract, api_key, model, customers, branches, economical):
    total = len(batch['files'])
    done = len(batch['items'])
    percent = round(100 * done / total)
    st.html(f'<div class="vi-progress-card"><div><span><strong>{done} / {total}</strong> Invoices Processed</span>'
            f'<strong>{percent}%</strong></div><progress value="{done}" max="{total}" '
            f'aria-label="Invoices processed"></progress></div>')
    batch_stats((('▤', 'blue', total, 'Invoices Uploaded'), ('✓', 'green', done, 'Processed'),
                 ('◌', 'blue', total - done, 'Remaining')))
    if st.container(key='vi_cancel').button('Cancel Processing', icon=':material/stop:'):
        if discard_batch(store, batch):
            st.rerun()
        return
    if not api_key:
        st.warning('Invoice scanning is unavailable until the scanner key is configured.')
        return
    futures = batch.setdefault('futures', {})
    if previous := batch.pop('future', None):
        futures[done] = previous
    if batch.get('draft_conflict'):
        st.error(batch['draft_conflict'])
        return
    window = 3 if economical else 1
    for index in range(done, min(done + window, total)):
        if index not in futures:
            futures[index] = scanner_pool().submit(
                scan_invoice, batch['files'][index], extract, api_key, model, customers, reread=not economical,
            )
    completed = list(batch['items'])
    for index in range(done, min(done + window, total)):
        future = futures[index]
        if not future.done():
            break
        error = ''
        try:
            cells = future.result()
        except InvoiceScanReview as exc:
            cells, error = {}, str(exc)
        except Exception:
            cells, error = {}, 'Scanning failed. Review the source and enter trip details or replace this batch.'
        branch = canonical_branch(cells.get('Branch'))
        cells['Branch'] = branch if branch in branches else (branches[0] if len(branches) == 1 else '')
        completed.append({'file': batch['files'][index], 'cells': cells, 'error': error})
    if len(completed) == done:
        return
    try:
        checkpoint_invoice_draft(store, batch, completed)
    except DraftChanged as exc:
        batch['draft_conflict'] = str(exc)
        st.error(str(exc))
        return
    except (SQLAlchemyError, ValueError):
        st.error('Could not save scan progress. Retrying…')
        return
    for index in range(done, len(completed)):
        del futures[index]
    if len(completed) == total:
        st.rerun()


@st.dialog('Duplicate invoices')
def duplicate_details(names):
    for name in names:
        st.write(name)


@st.dialog('Remove this invoice batch?')
def confirm_replace(store, batch):
    st.write('This clears the current invoice preview and edits.')
    if st.button('Remove Invoice Batch', type='primary') and discard_batch(store, batch):
        st.rerun()


@st.fragment
def render_invoice_entry(store, owner, rows, branches, extract, api_key, model, make_payload, *, economical=False):
    st.html(Path(__file__).with_name('vijay_invoice_entry.css'))
    with st.container(key='vijay_invoice_entry'):
        if count := st.session_state.pop('vijay_invoice_saved', None):
            st.success(f'{count} trip records saved. Open Records to view them.')
        if 'vi_draft_loaded' not in st.session_state:
            try:
                existing_draft = load_invoice_draft(store)
                batch = st.session_state.get(STATE)
                if existing_draft is not None:
                    st.session_state[STATE] = existing_draft
                elif batch is not None and not batch.get('draft_version'):
                    checkpoint_invoice_draft(store, batch, batch['items'])
            except (SQLAlchemyError, ValueError):
                st.error('Could not load your saved invoice draft. Try again.')
                st.button('Retry Draft')
                return
            st.session_state['vi_draft_loaded'] = True
        batch = st.session_state.get(STATE)
        if batch is None:
            st.html('<span class="vi-upload-state" aria-hidden="true"></span>')
            heading('Upload Your Bisleri Invoices', 'Upload invoices, review the extracted trips, and save them to Records.')
            with st.container(border=True, key='vijay_invoice_drop'):
                upload_slot, support = st.columns([1, 2.4], vertical_alignment='center')
                uploads = upload_slot.file_uploader(
                    'Upload Bisleri Invoices', type=['pdf', 'jpg', 'jpeg', 'png'],
                    accept_multiple_files=True, label_visibility='collapsed',
                    key='vijay_invoice_upload_' + st.session_state.get('vijay_invoice_upload_version', 'first'),
                )
                support.html('<div class="vi-upload-support">Supports PDF, JPG, PNG <span>·</span> '
                             'Multiple files allowed <small>Up to 12 MB per file</small></div>')
                if uploads:
                    if not api_key:
                        st.error('Invoice scanning is temporarily unavailable. Please try again later.')
                        return
                    if len(uploads) > 100 or sum(upload.size for upload in uploads) > 96 * 1024**2:
                        st.error('Choose up to 100 invoices and 96 MB per batch.')
                        return
                    files, duplicate_names, identities = [], [], set()
                    try:
                        for upload in uploads:
                            file = _file_payload(upload)
                            identity = source_document_id(file['data'])
                            if identity in identities:
                                duplicate_names.append(file['filename'])
                            else:
                                files.append({**file, 'document_id': identity})
                                identities.add(identity)
                    except ValueError as exc:
                        st.error(str(exc))
                        return
                    batch = {'id': uuid4().hex, 'files': files, 'items': [], 'duplicate_names': duplicate_names}
                    try:
                        checkpoint_invoice_draft(store, batch, [])
                    except DraftChanged as exc:
                        st.error(str(exc))
                        return
                    except (SQLAlchemyError, ValueError):
                        st.error('Could not save your upload. Try again.')
                        st.button('Retry Upload')
                        return
                    st.session_state[STATE] = batch
                    st.rerun()
            return
        items = batch['items']
        if len(items) < len(batch['files']):
            st.html('<span class="vi-processing-state" hidden></span>')
            heading('Processing Invoices', 'Scanning and creating trip previews from your Bisleri invoices…',
                    '<span class="vi-badge vi-spin"></span>')
            processing(store, batch, extract, api_key, model, saved_customers(rows), tuple(branches), economical)
            return
        existing = []
        for row in rows:
            if (row.get('created_by') == owner and row.get('report_scope') != 'Expense'
                    and not row.get('is_archived') and row.get('status') != 'Cancelled'):
                existing.append({'invoice_number': row.get('invoice_number'),
                                 'LR No.': trip_data(row).get('LR No.')})
        conflicts = invoice_conflicts([
            item['cells'].get('Invoice Number') for item in items
        ], existing)
        names = batch['duplicate_names'] + [items[i]['file']['filename'] for i in sorted(conflicts)]
        st.html('<span class="vi-review-state" hidden></span>')
        heading('Processing Completed', 'Draft saved. Review the trips before saving them to Records.',
                '<span class="vi-badge">✓</span>')
        batch_stats((('▤', 'green', len(items), 'Invoices Processed'), ('✓', 'green', len(items), 'Trip Records for Review'),
                     ('!', 'amber', len(names), 'Duplicates Found')))
        with st.container(border=True, key='vijay_invoice_preview'):
            title, duplicates = st.columns([3, 1])
            title.subheader(f'Trip Records ({len(items)})')
            if names and duplicates.button(f'View Duplicates ({len(names)})'):
                duplicate_details(names)
            if conflicts:
                st.warning('Correct any misread invoice numbers. For genuine duplicates, replace the batch with the invoices you want to save.')
            preview, issues = [], {}
            for index, item in enumerate(items):
                cells = item['cells']
                issue = ''
                try:
                    validated_cells(cells)
                except ValueError as exc:
                    issue = str(exc)
                issues[index] = issue
                freight = cells.get('Revenue Freight')
                day = parse_dtr_date(cells.get('Date'))
                preview.append({
                    'index': index,
                    'date': day.strftime('%d %b %Y') if day else (cells.get('Date') or '—'),
                    'invoice': cells.get('Invoice Number') or '—',
                    'vehicle': cells.get('Vehicle Number') or '—',
                    'route': f"{cells.get('From') or '—'} → {cells.get('To') or '—'}",
                    'customer': cells.get('Customer Name') or '—',
                    'capacity': cells.get('Vehicle Capacity') or '—',
                    'cases': '—' if cells.get('Case') is None else f"{cells['Case']:g}",
                    'jars': '—' if cells.get('Jar') is None else f"{cells['Jar']:g}",
                    'freight': format_inr(freight, 0 if float(freight).is_integer() else 2)
                    if freight not in ('', None) else '—',
                    'document': item['file'].get('document_id') or source_document_id(item['file']['data']),
                    'status': 'Possible duplicate' if index in conflicts else 'Review required' if issue else '',
                })
            event = _review_table(rows=preview, key=f'vi_review_{batch["id"]}', default=None)
            if isinstance(event, dict):
                index, nonce = event.get('index'), event.get('nonce')
                if (type(index) is int and 0 <= index < len(items) and isinstance(nonce, str)
                        and 0 < len(nonce) <= 64 and nonce != batch.get('review_action')):
                    batch['review_action'] = nonce
                    if event.get('action') == 'edit':
                        edit_trip(store, batch, index, tuple(branches), issues[index])
        controls = st.container(key='vi_preview_controls')
        replace, save = controls.columns([1, 1])
        if replace.button('Remove and Add New File', icon=':material/refresh:', width='stretch'):
            confirm_replace(store, batch)
        if save.button('Save to Records', type='primary', icon=':material/check:',
                       disabled=not items or bool(conflicts), width='stretch'):
            try:
                records = [make_payload(validated_cells(item['cells']), item['file']) for item in items]
                save_invoice_batch(store, owner, batch['id'], records, draft_version=batch['draft_version'])
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.error('The save could not be confirmed. Retry Save to Records.')
            else:
                st.session_state['vijay_invoice_saved'] = len(records)
                reset_batch()
                st.rerun()

