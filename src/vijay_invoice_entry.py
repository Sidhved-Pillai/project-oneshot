"""New Entry invoice upload, cancellable processing, and editable review."""
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path
from uuid import uuid4

import streamlit as st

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
from .vijay_lr_ui import _file_payload
from .vijay_workbook import prepare_row

STATE = 'vijay_invoice_batch'
NUMERIC = {'Case', 'Jar', 'Revenue Freight'}
REQUIRED = ('Date', 'Invoice Number', 'Vehicle Number', 'From', 'To', 'Customer Name',
            'Branch', 'Own / Outside', 'Revenue Freight', 'Case', 'Jar')


@st.cache_resource
def scanner_pool():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix='vijay-invoice')


def reset_batch():
    batch = st.session_state.pop(STATE, None)
    if batch and batch.get('future'):
        batch['future'].cancel()
    st.session_state['vijay_invoice_upload_version'] = uuid4().hex


def heading(title, description, badge=''):
    st.html(f'<div class="vi-hero"><div class="vi-art" aria-hidden="true"><i></i>'
            f'<b>Bisleri</b><span class="vi-front">INVOICE</span>{badge}</div><h1>{title}</h1><p>{description}</p></div>')


@st.dialog('Edit Trip')
def edit_trip(item, branches):
    st.html('<span class="vi-edit-dialog" hidden></span>')
    issue = invoice_number_issue(item['cells'].get('Invoice Number')) or item.get('error')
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
        for index, label in enumerate(FIELDS):
            column = columns[index % 2]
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
        except ValueError as exc:
            st.error(str(exc))
        else:
            item['cells'] = values
            item.pop('error', None)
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
def processing(batch, extract, api_key, model, customers, branches):
    total = len(batch['files'])
    done = len(batch['items'])
    percent = round(100 * done / total)
    st.html(f'<div class="vi-progress-card"><div><span><strong>{done} / {total}</strong> Invoices Processed</span>'
            f'<strong>{percent}%</strong></div><progress value="{done}" max="{total}" '
            f'aria-label="Invoices processed"></progress></div>')
    batch_stats((('▤', 'blue', total, 'Invoices Uploaded'), ('✓', 'green', done, 'Processed'),
                 ('◌', 'blue', total - done, 'Remaining')))
    if st.container(key='vi_cancel').button('Cancel Processing', icon=':material/stop:'):
        reset_batch()
        st.rerun()
    future = batch.get('future')
    if future is None:
        batch['future'] = scanner_pool().submit(scan_invoice, batch['files'][done], extract,
                                                api_key, model, customers)
    elif future.done():
        error = ''
        try:
            cells = future.result()
        except InvoiceScanReview as exc:
            cells, error = {}, str(exc)
        except Exception:
            cells, error = {}, 'Scanning failed. Review the source and enter trip details or remove this invoice.'
        branch = canonical_branch(cells.get('Branch'))
        cells['Branch'] = branch if branch in branches else (branches[0] if len(branches) == 1 else '')
        batch['items'].append({'file': batch['files'][done], 'cells': cells, 'error': error})
        batch['future'] = None
        if done + 1 == total:
            st.rerun()


@st.dialog('Duplicate invoices')
def duplicate_details(names):
    for name in names:
        st.write(name)


@st.dialog('Remove this invoice batch?')
def confirm_replace():
    st.write('This clears the current invoice preview and edits.')
    if st.button('Remove Invoice Batch', type='primary'):
        reset_batch()
        st.rerun()


@st.fragment
def render_invoice_entry(store, owner, rows, branches, extract, api_key, model, make_payload):
    st.html(Path(__file__).with_name('vijay_invoice_entry.css'))
    with st.container(key='vijay_invoice_entry'):
        if count := st.session_state.pop('vijay_invoice_saved', None):
            st.success(f'{count} trip records saved. Open Records to view them.')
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
                    st.session_state[STATE] = {'id': uuid4().hex, 'files': files, 'items': [],
                                               'duplicate_names': duplicate_names}
                    st.rerun()
            return
        items = batch['items']
        if len(items) < len(batch['files']):
            st.html('<span class="vi-processing-state" hidden></span>')
            heading('Processing Invoices', 'Scanning and creating trip previews from your Bisleri invoices…',
                    '<span class="vi-badge vi-spin"></span>')
            processing(batch, extract, api_key, model, saved_customers(rows), tuple(branches))
            return
        existing = []
        for row in rows:
            if (row.get('created_by') == owner and row.get('report_scope') != 'Expense'
                    and not row.get('is_archived') and row.get('status') != 'Cancelled'):
                existing.append({'invoice_number': row.get('invoice_number'),
                                 'LR No.': trip_data(row).get('LR No.')})
        conflicts = invoice_conflicts([
            item['cells'].get('Invoice Number') if not item.get('excluded') else None for item in items
        ], existing)
        names = batch['duplicate_names'] + [items[i]['file']['filename'] for i in sorted(conflicts)]
        active = [item for item in items if not item.get('excluded')]
        st.html('<span class="vi-review-state" hidden></span>')
        heading('Processing Completed', 'Review the extracted trips before saving them to Records.',
                '<span class="vi-badge">✓</span>')
        batch_stats((('▤', 'green', len(items), 'Invoices Processed'), ('✓', 'green', len(active), 'Trip Records for Review'),
                     ('!', 'amber', len(names), 'Duplicates Found')))
        with st.container(border=True, key='vijay_invoice_preview'):
            title, duplicates = st.columns([3, 1])
            title.subheader(f'Trip Records ({len(active)})')
            if names and duplicates.button(f'View Duplicates ({len(names)})'):
                duplicate_details(names)
            if conflicts:
                st.warning('Edit the flagged invoice numbers or exclude duplicate trips before saving.')
            header = st.container(key='vi_table_header')
            columns = ('#', 'Date', 'Invoice No.', 'Vehicle No.', 'From – To', 'Customer Name',
                       'Vehicle Type', 'Case', 'Jar', 'Freight Charge (₹)', 'Document ID')
            labels, actions = header.columns([8, 1.15], vertical_alignment='center')
            labels.html('<div class="vi-table-labels">' + ''.join(f'<span>{label}</span>' for label in columns) + '</div>')
            actions.html('<div class="vi-action-label">Actions</div>')
            for index, item in enumerate(items):
                cells = item['cells']
                issue = ''
                try:
                    validated_cells(cells)
                    status = 'Ready'
                except ValueError as exc:
                    status, issue = 'Review required', str(exc)
                if index in conflicts:
                    status = 'Possible duplicate'
                if item.get('excluded'):
                    status = 'Excluded'
                freight = cells.get('Revenue Freight')
                day = parse_dtr_date(cells.get('Date'))
                info = {
                    '#': index + 1,
                    'Date': day.strftime('%d %b %Y') if day else (cells.get('Date') or '—'),
                    'Invoice No.': cells.get('Invoice Number') or '—',
                    'Vehicle No.': cells.get('Vehicle Number') or '—',
                    'From – To': f"{cells.get('From') or '—'} → {cells.get('To') or '—'}",
                    'Customer Name': cells.get('Customer Name') or '—',
                    'Vehicle Type': cells.get('Vehicle Capacity') or '—',
                    'Case': '—' if cells.get('Case') is None else f"{cells['Case']:g}",
                    'Jar': '—' if cells.get('Jar') is None else f"{cells['Jar']:g}",
                    'Freight Charge (₹)': format_inr(freight) if freight not in ('', None) else '—',
                    'Document ID': item['file'].get('document_id') or source_document_id(item['file']['data']),
                }
                row = st.container(key=f'vi_trip_{index}')
                details, action = row.columns([8, 1.15], vertical_alignment='center')
                document = escape(info.pop('Document ID'), quote=True)
                cells_html = ''.join(
                    f'<div><dt>{escape(label)}</dt><dd title="{escape(str(value), quote=True)}">{escape(str(value))}</dd></div>'
                    for label, value in info.items()
                )
                cells_html += f'<div><dt>Document ID</dt><dd><span class="vi-document" title="{document}">{document[:16]}…</span></dd></div>'
                details.html(f'<dl class="vi-trip-details" aria-label="Trip preview">{cells_html}</dl>')
                row_actions = action.container(key=f'vi_actions_{index}', horizontal=True, vertical_alignment='center')
                if row_actions.button('Edit', icon=':material/edit:', key=f'vijay_invoice_edit_{batch["id"]}_{index}'):
                    edit_trip(item, tuple(branches))
                if status != 'Ready':
                    action.caption(status)
                if issue and not item.get('excluded'):
                    details.caption(issue)
                if row_actions.checkbox('Exclude', value=item.get('excluded', False),
                                   key=f'vijay_invoice_exclude_{batch["id"]}_{index}') != item.get('excluded', False):
                    item['excluded'] = not item.get('excluded', False)
                    st.rerun()
        controls = st.container(key='vi_preview_controls')
        replace, save = controls.columns([1, 1])
        if replace.button('Remove and Add New File', icon=':material/refresh:', width='stretch'):
            confirm_replace()
        if save.button('Save to Records', type='primary', icon=':material/check:',
                       disabled=not active or bool(conflicts), width='stretch'):
            try:
                records = [make_payload(validated_cells(item['cells']), item['file']) for item in active]
                save_invoice_batch(store, owner, batch['id'], records)
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.error('The save could not be confirmed. Retry Save to Records.')
            else:
                st.session_state['vijay_invoice_saved'] = len(records)
                reset_batch()
                st.rerun()

