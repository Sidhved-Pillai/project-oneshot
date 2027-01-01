"""Filter controls submitted as one request rather than per-field reruns."""
import datetime as dt
import json

import streamlit as st

from .record_filters_v3 import RECORD_TYPES, TRIP_RECORDS, DIRECT_EXPENSES, direct_expense_headings
from .vehicle_normalization import canonical_vehicle_number
from .vehicle_placer import CANONICAL_VEHICLE_PLACERS
from .number_format import format_inr
from .operational_dates_v2 import OPERATIONS_START
from .route_expense_export import route_export_row
from .expense_amounts import expense_amounts
from .record_lookup import identifier_matches
from .branch_names import canonical_branch
from .company_catalog import ADD_NEW, NEEDS_COMPANY_REVIEW, COMPANY_REVIEW_USERS, company_choices, is_unapproved_company
from .records_filter_url import decode_filters, encode_filters
from .row_cache_digest import row_cache_digest


@st.cache_data(show_spinner=False, max_entries=16, hash_funcs={list: row_cache_digest})
def _record_filter_options(rows, saved_companies):
    """Reuse the fixed choices when paging, sorting, or submitting the same records."""
    vehicles = sorted({canonical_vehicle_number(r.get('vehicle_number')) for r in rows} - {''})
    branches = ['All', *sorted({canonical_branch(r.get('branch')) for r in rows} - {''}, key=str.casefold)]
    companies = ['All', *(name for name in company_choices(rows, saved_companies) if name and name != ADD_NEW)]
    lr_numbers, invoice_numbers = set(), set()
    for row in rows:
        raw = row.get('dtr_data') or {}
        if isinstance(raw, str):
            raw = json.loads(raw)
        if value := raw.get('LR No.'):
            lr_numbers.add(str(value).strip())
        if value := row.get('invoice_number') or raw.get('Invoice No.'):
            invoice_numbers.add(str(value).strip())
    return vehicles, branches, companies, lr_numbers, invoice_numbers


def render_filters(rows, user, today, saved_companies=()):
    designed_records = user in {'Shyam', 'Sid', 'Nikhil', 'Nikhat', 'Vijay', 'Ajit', 'Nitish', 'Gopal', 'Manish', 'Ashok'}
    vehicles, branches, companies, lr_numbers, invoice_numbers = _record_filter_options(rows, saved_companies)
    if user in COMPANY_REVIEW_USERS and any(is_unapproved_company(row) for row in rows):
        companies.append(NEEDS_COMPANY_REVIEW)
    defaults = dict(start=today.replace(day=1), end=today, record_type=TRIP_RECORDS,
                    branch='All', company='All', vehicle='All', placer='All', ownership='Both', amount='All', heading='All',
                    without_evidence=False, order='↓', lr_number='', invoice_number='')
    saved_key = f'applied_records_filters_{user}'
    url_key = f'oneshot_records_{user.casefold()}'
    if saved_key not in st.session_state:
        restored = decode_filters(st.query_params.get(url_key))
        if restored:
            st.session_state[saved_key] = restored
    applied = {**defaults, **st.session_state.get(saved_key, {})}
    if user == 'Vijay':
        applied.update(branch='All', company='All', placer='All', ownership='Both')

    def widget_key(field):
        key = f'records_filter_draft_{user}_{field}'
        st.session_state.setdefault(key, applied[field])
        return key
    def reset_filters():
        st.session_state[saved_key] = dict(defaults)
        st.query_params.pop(url_key, None)
        st.session_state['records_without_invoice_evidence'] = False
        st.session_state['records_sort_arrow'] = '↓'
        for field, value in defaults.items():
            st.session_state[f'records_filter_draft_{user}_{field}'] = value
    with st.form(f'records_filters_batch_{user}', border=False):
        if designed_records:
            st.markdown('<div class="sr-filter-title">&#9661; &nbsp; Filters</div>', unsafe_allow_html=True)
            if user == 'Vijay':
                c,a,b,vehicle_col = st.columns(4)
            elif user == 'Ashok':
                c,a,b,branch_col,vehicle_col = st.columns(5)
                placer_col = None
            else:
                c,a,b,branch_col,placer_col,vehicle_col = st.columns(6)
        else:
            a,b,c,branch_col = st.columns(4)
        start = a.date_input('Date From', key=widget_key('start'), format='DD/MM/YYYY', min_value=OPERATIONS_START)
        end = b.date_input('Date To', key=widget_key('end'), format='DD/MM/YYYY', min_value=OPERATIONS_START)
        kind = c.selectbox('Record Type', RECORD_TYPES, key=widget_key('record_type'))
        branch = 'All'
        if user != 'Vijay':
            branch_key = widget_key('branch')
            if st.session_state[branch_key] not in branches:
                st.session_state[branch_key] = 'All'
            branch = branch_col.selectbox('Branch', branches, key=branch_key)
        if designed_records:
            if user == 'Vijay':
                lr_col,invoice_col,reset_col,apply_col = st.columns([1,1,.48,.72])
            elif user == 'Ashok':
                company_col,lr_col,invoice_col,reset_col,apply_col = st.columns([1.2,1,1,.48,.72])
            else:
                own_col,company_col,lr_col,invoice_col,reset_col,apply_col = st.columns([1,1.2,1,1,.48,.72])
                a,b,c = placer_col,vehicle_col,own_col
        else:
            a,b,c = st.columns(3)
            company_col = st
        def select(column, label, options, field):
            key = widget_key(field)
            if st.session_state[key] not in options:
                st.session_state[key] = options[0]
            return column.selectbox(label, options, key=key,
                format_func=(lambda item: 'All' if item == 'All' else format_inr(item)) if label == 'By Amount' else str)
        vehicle_column = vehicle_col if designed_records else (b if kind == TRIP_RECORDS and user != 'Ashok' else a)
        vehicle = select(vehicle_column,'Vehicle no.',['All',*vehicles],'vehicle')
        company = 'All' if user == 'Vijay' else select(company_col,'Company Name',companies,'company')
        placer, ownership, amount, heading = 'All', 'Both', 'All', 'All'
        if kind == TRIP_RECORDS:
            if user not in {'Ashok', 'Vijay'}:
                placer = select(a,'Vehicle placed by',['All',*CANONICAL_VEHICLE_PLACERS],'placer')
                ownership = select(c,'Own or outside',['Both','Own','Outside'],'ownership')
        elif kind == DIRECT_EXPENSES:
            expenses = [r for r in rows if r.get('report_scope') == 'Expense']
            amounts = sorted({float(value) for row in expenses for value in expense_amounts(row)})
            expenses += [projected for row in rows if (projected := route_export_row(row)) is not None]
            if user in {'Ashok', 'Vijay'} and designed_records:
                amount_col, heading_col = st.columns(2)
            else:
                amount_col, heading_col = (placer_col if designed_records else b), c
            amount = select(amount_col,'By Amount',['All',*amounts],'amount')
            heading = select(heading_col,'Heading',['All',*direct_expense_headings(expenses)],'heading')
        if designed_records:
            a,b = lr_col,invoice_col
        else:
            a,b = st.columns(2)
        def identifier_select(column, label, field, values):
            key = widget_key(field)
            options = ['', *sorted((values | {applied[field], st.session_state[key]}) - {''}, key=str.casefold)]
            return column.selectbox(
                label, options, key=key,
                format_func=lambda value: value or 'All', accept_new_options=True,
            )
        lr_number = identifier_select(a, 'LR No.', 'lr_number', lr_numbers)
        invoice_number = identifier_select(b, 'Invoice No.', 'invoice_number', invoice_numbers)
        if designed_records:
            reset_col.form_submit_button('Reset', on_click=reset_filters, use_container_width=True)
            submitted = apply_col.form_submit_button('Apply Filters', type='primary', use_container_width=True)
        else:
            submitted = st.form_submit_button('Apply Filters', type='primary')
    if submitted:
        if start > end:
            st.error('Records from must be on or before Records to. Previous filters remain applied.')
        else:
            applied = dict(start=start,end=end,record_type=kind,branch=branch,company=company,vehicle=vehicle,placer=placer,
                           ownership=ownership,amount=amount,heading=heading,
                           without_evidence=applied.get('without_evidence', False), order=applied.get('order', '↓'),
                           lr_number=lr_number.strip(), invoice_number=invoice_number.strip())
            st.session_state[saved_key] = applied
            st.query_params[url_key] = encode_filters(applied)
    return applied


def filter_identifiers(rows, filters):
    """Case-insensitive partial identifier search, preserving full invoice numbers."""
    return [row for row in rows if identifier_matches(row, filters)]
