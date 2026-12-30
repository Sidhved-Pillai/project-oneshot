"""Grouped review of unsent balance, UPI reimbursement and Billtee requests."""
import json
import math
import hashlib
import html
import re
import datetime as dt
from difflib import SequenceMatcher
from decimal import Decimal
from collections import defaultdict
from functools import cache, lru_cache
from time import monotonic

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from .branch_names import canonical_branch
from .number_format import format_inr
from .reimbursement_owner import reimbursement_owner
from .payment_access import PENDING_PAYMENT_USERS
from .dtr_dates import parse_dtr_date
from .operational_dates import OPERATIONS_START
from .transporter_profiles import (TRANSPORTER_ALIASES, TRANSPORTER_NAMES_PENDING_REVIEW,
                                   canonical_transporter_name)


def transporter_key(name):
    words = re.sub(r'\b(?:shree|shri+|sri)\b', 'shree', str(name or '').casefold())
    value = re.sub(r'[^a-z0-9]', '', words)
    return value.replace('vikash', 'vikas')


def ledger_transporter_key(name):
    return transporter_key(canonical_transporter_name(name))


@lru_cache(maxsize=32768)
def _similar_transporter_names(left, right, threshold):
    matcher = SequenceMatcher(None, left, right)
    return matcher.quick_ratio() >= threshold and matcher.ratio() >= threshold


_EXACT_TRANSPORTER_KEYS = {
    transporter_key(name) for name in (*TRANSPORTER_ALIASES, *TRANSPORTER_NAMES_PENDING_REVIEW)
}


def bank_ready(item):
    return all(str(item['profile'].get(field) or '').strip() for field in ('BNF_NAME','BENE_ACC_NO','BENE_IFSC'))


def data(value):
    if isinstance(value, dict):
        return value
    try:
        return json.loads(value or '{}')
    except (TypeError, ValueError):
        return {}


def amount(value):
    try:
        value = float(value or 0)
        return value if math.isfinite(value) else 0.0
    except (TypeError, ValueError):
        return 0.0


def set_group_selection(selected_key, toggle_key, generation_key, request_numbers):
    st.session_state[selected_key] = set(request_numbers) if st.session_state[toggle_key] else set()
    st.session_state[generation_key] = st.session_state.get(generation_key, 0) + 1


def sync_group_selection(selected_key, toggle_key, editor_key, request_numbers):
    selected = set(st.session_state.get(selected_key, set()))
    for index, changes in st.session_state.get(editor_key, {}).get('edited_rows', {}).items():
        request_number = request_numbers[int(index)]
        if changes.get('Select'):
            selected.add(request_number)
        elif changes.get('Select') is False:
            selected.discard(request_number)
    st.session_state[selected_key] = selected
    st.session_state[toggle_key] = bool(request_numbers) and all(number in selected for number in request_numbers)


def payment_groups(trips, kind, requests, profiles, *, consolidate_aliases=False):
    groups = defaultdict(list)
    for trip in trips:
        if trip.get('report_scope') == 'Expense' or trip.get('is_archived') or trip.get('status') == 'Cancelled':
            continue
        raw = data(trip.get('dtr_data'))
        if kind == 'balance':
            if str(trip.get('ownership_type') or '').strip().lower().startswith('own'):
                continue
            value = amount(trip.get('balance_amount'))
            profile = data(trip.get('rtgs_data'))
            saved_name = str(trip.get('transporter_name') or raw.get('Transporter Name') or '')
            name = str(trip.get('_pending_transporter_name') or saved_name).strip()
            if consolidate_aliases:
                canonical_name = canonical_transporter_name(saved_name)
                name = canonical_name if canonical_name in TRANSPORTER_ALIASES else canonical_transporter_name(name)
            name = name or 'Transporter not specified'
            owner = ''
            profile = {**profile, 'BNF_NAME':profile.get('BNF_NAME') or trip.get('beneficiary_name','')}
        else:
            value = amount(raw.get('Billtee')) if kind == 'billtee' else amount(trip.get('upi'))
            owner = reimbursement_owner(trip)
            profile = profiles.get(owner, {})
            name = owner or 'Payer not specified'
            saved_name = name
        if value <= 0:
            continue
        payment = requests.get(trip.get('request_number'))
        status = 'RTGS Done' if payment and payment.get('rtgs_done') else 'Sent to RTGS' if payment else 'Pending'
        # Keep different beneficiary accounts separate even when transporter names match.
        key = (name.casefold(), owner, *(str(profile.get(field) or '').strip() for field in ('BNF_NAME','BENE_ACC_NO','BENE_IFSC')))
        groups[key].append({'trip':trip, 'name':name, 'profile':profile, 'amount':value, 'status':status,
                            'search_name':saved_name})
    if kind != 'balance':
        return list(groups.values())
    def bank_accounts(items):
        return {
            (re.sub(r'\s+', '', str(item['profile']['BENE_ACC_NO'])),
             re.sub(r'\s+', '', str(item['profile']['BENE_IFSC'])).upper())
            for item in items if item['profile'].get('BENE_ACC_NO') and item['profile'].get('BENE_IFSC')
        }

    exact_keys = _EXACT_TRANSPORTER_KEYS if consolidate_aliases else {
        transporter_key(name) for name in TRANSPORTER_NAMES_PENDING_REVIEW
    }
    combined = []
    candidates = defaultdict(list)
    keyed_groups = ((transporter_key(group[0]['name']), group) for group in groups.values())
    for key, group in sorted(keyed_groups, key=lambda pair: (pair[0], pair[1][0]['name'])):
        digits = tuple(re.findall(r'\d+', key))
        accounts = bank_accounts(group)
        matches = []
        for other, known, known_accounts in candidates[digits]:
            if key == other:
                matches.append((known, known_accounts))
                continue
            if len(key) < 8 or key in exact_keys or other in exact_keys:
                continue
            if accounts & known_accounts:
                threshold = .72
            elif abs(len(key) - len(other)) <= max(len(key), len(other)) * .06:
                threshold = .94
            else:
                continue
            if _similar_transporter_names(key, other, threshold):
                matches.append((known, known_accounts))
        if len(matches) == 1:
            known, known_accounts = matches[0]
            known.extend(group)
            known_accounts.update(accounts)
        else:
            known = list(group)
            combined.append(known)
            candidates[digits].append((key, known, accounts))
    # Prefer an approved master name, then the most common spelling.
    for group in combined:
        counts = defaultdict(int)
        for item in group:
            counts[item['name']] += 1
        name = max(counts, key=lambda n: (consolidate_aliases and n in TRANSPORTER_ALIASES, counts[n], len(n), n))
        for item in group:
            item['name'] = name
    return combined


def pending_summary(trips, balance_requests, upi_requests, balance_trips=None):
    """Overall unsent trip totals, independent of filters and bank readiness."""
    totals = {}
    for kind, queued in [('balance', balance_requests), ('upi', upi_requests)]:
        entries = [item for group in payment_groups(balance_trips if kind == 'balance' and balance_trips is not None else trips, kind, queued, {})
                   for item in group if item['status'] == 'Pending']
        totals[kind] = {'count':len(entries),
                        'amount':sum((Decimal(str(item['amount'])) for item in entries), Decimal('0'))}
    return totals


def summary_cards(totals):
    truck = '<path d="M2 5h12v10H2zM14 9h4l4 4v2h-8z"/><circle cx="6" cy="17" r="2"/><circle cx="18" cy="17" r="2"/>'
    wallet = '<path d="M3 6h17v14H3zM3 6V4l13-2v4M15 11h6v5h-6z"/><circle cx="17.5" cy="13.5" r=".7"/>'
    car = '<path d="M4 10l2-6h12l2 6M3 10h18v9H3zM5 19v2M19 19v2M6 14h2M16 14h2"/>'
    cards = [
        ('green', truck, 'Pending Balance Payment Requests', str(totals['balance']['count']), 'Trips not yet sent to RTGS'),
        ('green', wallet, 'Pending Balance Payment Amount To Clear', format_inr(totals['balance']['amount']), 'Total balance payment pending'),
        ('red', car, 'Pending UPI Requests', str(totals['upi']['count']), 'Trip reimbursements not yet sent to RTGS'),
        ('red', wallet, 'Pending UPI Amount To Clear', format_inr(totals['upi']['amount']), 'Total UPI amount pending'),
    ]
    content = ''.join(
        f'<article class="pp-summary-card {color}" aria-label="{html.escape(title)}">'
        f'<div class="pp-summary-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true">{icon}</svg></div>'
        f'<div class="pp-summary-copy"><div class="pp-summary-label">{title}</div>'
        f'<strong>{value}</strong><small>{description}</small></div></article>'
        for color,icon,title,value,description in cards)
    st.markdown('<div class="pp-summary-grid">' + content + '</div>', unsafe_allow_html=True)


def send_reviewed_group(selected, kind, user, store):
    if not selected:
        st.warning('Select at least one Pending trip to send.')
        return
    try:
        count = store.send_pending_payments(selected, kind, user)
    except ValueError as exc:
        st.error(str(exc))
    else:
        st.session_state['pending_payment_notice'] = f'Sent {count} payment(s) to RTGS.'
        if kind == 'balance' and count:
            st.session_state['pending_bill_history_open'] = True
        st.rerun()


@st.dialog('Print Bill', width='large')
def view_balance_bills(bills, store, user, ledger_preview=None):
    from .balance_bill_v3 import render_bill_html, export_bill
    choices = {row['id']:f"BP-{row['id']:06d} · {row['transporter_name']} · {row['trip_count']} trips · {format_inr(row['amount'])}" for row in bills}
    if ledger_preview is not None:
        choices[None] = 'Current Ledger balance'
    chosen = st.selectbox('Bill', list(choices), format_func=choices.get)
    if chosen is None:
        if ledger_preview is None:
            return
        bill = ledger_preview
    else:
        try:
            bill = store.get_balance_bill(chosen, user)
        except ValueError as exc:
            st.error(str(exc))
            return
    content = render_bill_html(bill)
    excel_col, print_col = st.columns(2)
    excel_col.download_button('Download Excel bill', export_bill(bill),
        f'{bill["bill_number"]}.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    print_col.download_button('Download printable bill', content,
        f'{bill["bill_number"]}.html', 'text/html')
    components.html(content, height=650, scrolling=True)


def render_payment_styles():
    st.markdown('''<style>
    .st-key-pending_payments_surface{color:#101a32}
    .pp-summary-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:0 0 26px}
    .pp-summary-card{position:relative;overflow:hidden;display:flex;align-items:flex-start;gap:14px;padding:22px 18px;min-height:160px;border:1px solid #e2eaf2;border-radius:17px;background:linear-gradient(130deg,#fff,#f8fcfa);box-shadow:0 5px 20px rgba(35,65,95,.035)}
    .pp-summary-card.red{background:linear-gradient(130deg,#fff,#fff8f8)}
    .pp-summary-card:after{content:"";position:absolute;right:-22px;bottom:-35px;width:65%;height:95px;border-radius:75% 25% 0 0;background:linear-gradient(130deg,transparent,#dff3eb);transform:rotate(-13deg);pointer-events:none}
    .pp-summary-card.red:after{background:linear-gradient(130deg,transparent,#fce0e4)}
    .pp-summary-icon{position:relative;z-index:1;display:grid;place-items:center;flex:0 0 43px;width:43px;height:43px;border-radius:13px;background:#e0f5ec;color:#11714f}
    .pp-summary-card.red .pp-summary-icon{background:#fde3e7;color:#c52235}
    .pp-summary-icon svg{width:25px;height:25px}
    .pp-summary-copy{position:relative;z-index:1;min-width:0}
    .pp-summary-label{font-size:12px;line-height:1.45;color:#26334d;min-height:36px;font-weight:600}
    .pp-summary-copy strong{display:block;margin:7px 0 6px;font-size:clamp(19px,2vw,28px);line-height:1.2;letter-spacing:-.6px;color:#0c162e;overflow-wrap:anywhere}
    .pp-summary-copy small{display:block;color:#78859e;font-size:11px;line-height:1.45}
    @media(max-width:1000px){.pp-summary-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
    @media(max-width:520px){.pp-summary-grid{grid-template-columns:1fr}.pp-summary-card{min-height:130px}}
    .pp-intro{display:flex;align-items:center;gap:18px;margin:22px 0 24px}.pp-icon{display:grid;place-items:center;width:56px;height:56px;border-radius:15px;background:#ddf7ed;color:#147453;font-size:34px;font-weight:800}.pp-intro h2{margin:0;padding:0;color:#0b1530;font-size:26px}.pp-intro p{margin:5px 0 0;color:#72809c;font-size:14px}
    .st-key-pending_toolbar [data-testid="stHorizontalBlock"]{align-items:center}
    .st-key-pending_toolbar button{white-space:nowrap;font-size:12px!important;border:1px solid #dbe5ee;border-radius:24px;background:#fff;box-shadow:none;min-height:42px;padding:7px 14px}
    .st-key-pending_toolbar button[kind="primary"]{background:#e1f7ec!important;color:#105d46!important;border:1px solid #a4ddc9!important;box-shadow:none!important}
    .st-key-pending_toolbar [data-baseweb="input"],.st-key-pending_toolbar [data-baseweb="select"]{font-size:12px}
    .st-key-pending_toolbar [data-testid="stSelectbox"],.st-key-pending_toolbar [data-testid="stTextInput"]{padding:0!important;margin:0!important;border:0!important;background:transparent!important;box-shadow:none!important}
    .st-key-pending_toolbar [data-baseweb="input"],.st-key-pending_toolbar [data-baseweb="select"]>div{height:44px!important;min-height:44px!important;border-radius:12px!important}
    .st-key-pending_toolbar button{height:44px!important;max-width:100%;overflow:hidden}
    .st-key-pending_toolbar button p{font-size:13px!important;white-space:nowrap!important}
    .st-key-pending_pagination button{min-width:36px!important;height:36px!important;min-height:36px!important;padding:0 9px!important;border:0!important;box-shadow:none!important;background:transparent;color:#617080}
    .st-key-pending_pagination button[kind="primary"]{border-radius:50%!important;background:#1599ed!important;color:white!important}
    .st-key-pending_pagination{width:fit-content!important;max-width:100%!important;margin:16px auto 4px!important}
    .st-key-pending_pagination>[data-testid="stVerticalBlock"]{width:fit-content!important}
    .st-key-pending_pagination [data-testid="stHorizontalBlock"]{width:fit-content!important;gap:6px!important;flex-wrap:nowrap!important}
    .st-key-pending_pagination [data-testid="stColumn"]{flex:0 0 auto!important;width:auto!important;min-width:36px!important}
    .pp-missing{font-size:11px;color:#a15b19;margin-top:4px;line-height:1.4}
    [class*="st-key-pending_card_"]{background:linear-gradient(125deg,#fff,#fbfdff)!important;border:1px solid #e2eaf2!important;border-radius:16px!important;padding:12px!important;box-shadow:0 6px 20px rgba(30,60,90,.035)!important;margin-bottom:10px}
    [class*="st-key-pending_card_"] [data-testid="stHorizontalBlock"]{align-items:center}
    .pp-identity{display:flex;gap:13px;align-items:center;min-height:50px}.pp-avatar{display:grid;place-items:center;flex-shrink:0;width:45px;height:45px;border-radius:50%;background:#d4f4e7;border:1px solid #b8e6d4;color:#0d7153;font-size:21px;font-weight:700}.pp-name{color:#0d1731;font-weight:750;font-size:17px;overflow-wrap:anywhere}.pp-meta{color:#7b86a1;font-size:12px;margin-top:3px}.pp-total span{display:block;color:#7b86a1;font-size:12px}.pp-total strong{color:#101a32;font-size:20px}
    [class*="st-key-pending_submit_"] button{background:#267b5f!important;color:white!important;border:0!important;border-radius:11px!important;box-shadow:none!important;font-size:12px!important;white-space:nowrap;min-height:40px!important}
    [class*="st-key-pending_submit_"] button:disabled{opacity:.4}
    [class*="st-key-pending_expand_"] button{border:0!important;border-radius:50%!important;width:32px!important;min-width:32px!important;min-height:32px!important;padding:0!important;background:#f4f7fb!important;box-shadow:none!important}
    [class*="st-key-pending_card_"] [data-testid="stForm"]{border:0;padding:0}
    [class*="st-key-pending_card_"] [data-testid="stDataFrame"]{box-shadow:none!important;border-radius:10px!important}
    </style><div class="pp-intro"><div class="pp-icon">₹</div><div><h2>Pending Payments</h2><p>Review and send pending Balance Payments, UPI or Billtee payments.</p></div></div>''', unsafe_allow_html=True)


def render_pending_payments(user, trips, balance_requests, upi_requests, store):
    if user not in PENDING_PAYMENT_USERS:
        return

    # Keep read reuse local to this app run. Refresh the snapshot on the next
    # interaction after 30 seconds so other sessions’ changes become visible.
    @cache
    def balance_snapshot():
        return store.settlement_snapshot(user)

    @cache
    def clearings(kind):
        return store.reimbursement_clearings(user, kind)

    @cache
    def overview_totals():
        from .ledger_overview import outstanding_totals
        return outstanding_totals(trips, balance_snapshot()[0], clearings('upi'), clearings('billtee'))

    @cache
    def reimbursement_profiles():
        return store.pending_upi_profiles(user)

    @cache
    def reimbursement_inputs(kind):
        queued = upi_requests if kind == 'upi' else store.list_billtee_payments()
        return queued, reimbursement_profiles(), clearings(kind)

    @cache
    def balance_bills():
        return store.list_balance_bills(user)

    refresh_at = monotonic() + 30

    @st.fragment
    def render():
        nonlocal refresh_at
        if monotonic() >= refresh_at:
            for reader in (balance_snapshot, clearings, overview_totals, reimbursement_profiles,
                           reimbursement_inputs, balance_bills):
                reader.cache_clear()
            refresh_at = monotonic() + 30

        kind = st.session_state.get('pending_kind_card', 'balance')
        if hasattr(store, 'settlement_snapshot') and hasattr(store, 'reimbursement_clearings'):
            from .ledger_overview import render_ledger_overview
            render_ledger_overview(kind, overview_totals())
        if kind in ('upi', 'billtee') and hasattr(store, 'reimbursement_clearings'):
            from .reimbursement_ledger_ui import render_reimbursement_cards
            render_reimbursement_cards(user, trips, kind, store, inputs=reimbursement_inputs(kind))
        elif kind == 'balance' and hasattr(store, 'settlement_snapshot'):
            from .balance_ledger_ui import render_balance_cards
            render_balance_cards(user, trips, upi_requests, store, snapshot=balance_snapshot(),
                                 load_bills=balance_bills)
        else:
            render_legacy_pending_payments(user, trips, balance_requests, upi_requests, store)

    render()


def render_legacy_pending_payments(user, trips, balance_requests, upi_requests, store):
    render_payment_styles()
    from .balance_reconciliation import balance_view
    closing = store.list_balance_reconciliations() if hasattr(store, 'list_balance_reconciliations') else []
    balance_trips, credits = balance_view(trips, balance_requests, closing)
    summary_cards(pending_summary(trips, balance_requests, upi_requests, balance_trips))
    kind = st.session_state.get('pending_kind_card', 'balance')
    profiles = store.pending_upi_profiles(user) if kind in ('upi', 'billtee') else {}
    queued = store.list_billtee_payments() if kind == 'billtee' else balance_requests if kind == 'balance' else upi_requests
    groups = payment_groups(balance_trips if kind == 'balance' else trips, kind, queued, profiles)
    with st.container(key='pending_toolbar'):
        balance_col, upi_col, billtee_col, search_col, branch_col, sort_col = st.columns([1.5,.75,.85,2.1,1.5,2.2], gap='small')
        balance_col.button('Balance Payment', icon=':material/local_shipping:',
                           type='primary' if kind == 'balance' else 'secondary', use_container_width=True,
                           on_click=st.session_state.update, args=({'pending_kind_card':'balance'},))
        upi_col.button('UPI', icon=':material/directions_car:',
                       type='primary' if kind == 'upi' else 'secondary', use_container_width=True,
                       on_click=st.session_state.update, args=({'pending_kind_card':'upi'},))
        billtee_col.button('Billtee', icon=':material/receipt_long:',
                       type='primary' if kind == 'billtee' else 'secondary', use_container_width=True,
                       on_click=st.session_state.update, args=({'pending_kind_card':'billtee'},))
        suggestions = ['', *sorted({group[0]['name'] for group in groups
                                    if any(item['status'] == 'Pending' for item in group)}, key=str.casefold)]
        search_key = f'pending_search_suggestion_{kind}'
        entered = st.session_state.get(search_key, '')
        if entered and entered not in suggestions:
            suggestions.append(entered)
        search = search_col.selectbox('Search transporter / payer', suggestions, accept_new_options=True,
            placeholder='Search branch head…' if kind == 'billtee' else 'Search payer…' if kind == 'upi' else 'Search transporter…',
            label_visibility='collapsed', key=search_key)
        branch = branch_col.selectbox('Branch', ['All Branches','Andheri','Pune','Vadodara','Wada'], label_visibility='collapsed', key='pending_branch')
        sort = sort_col.selectbox('Sort by', ['Total Amount (High to Low)','Name'], label_visibility='collapsed', key='pending_sort')
    from_col, to_col = st.columns(2)
    start = from_col.date_input('Trips from', value=OPERATIONS_START, min_value=OPERATIONS_START, format='DD/MM/YYYY', key='pending_date_from')
    end = to_col.date_input('Trips to', value=max(dt.date.today(), OPERATIONS_START), min_value=OPERATIONS_START, format='DD/MM/YYYY', key='pending_date_to')
    if start > end:
        st.error('Choose an end date on or after the start date.')
        return
    bills = store.list_balance_bills(user) if kind == 'balance' and hasattr(store, 'list_balance_bills') else []
    filtered = []
    for group in groups:
        matching = [item for item in group
                    if (branch == 'All Branches' or canonical_branch(item['trip'].get('branch')) == branch)
                    and item['status'] == 'Pending'
                    and parse_dtr_date(item['trip'].get('trip_date')) is not None
                    and start <= parse_dtr_date(item['trip'].get('trip_date')) <= end]
        matching.sort(key=lambda item:(str(item['trip'].get('trip_date')), item['trip']['request_number']))
        if matching and (not search or transporter_key(search) in transporter_key(' '.join(str(i.get('search_name',''))+' '+i['name']+' '+str(i['profile'].get('BNF_NAME','')) for i in matching))):
            filtered.append(matching)
    filtered.sort(key=lambda group: -sum(item['amount'] for item in group) if sort.startswith('Total') else group[0]['name'].casefold())
    st.caption(f"{sum(len(group) for group in filtered)} requests · {len(filtered)} groups · {format_inr(sum(item['amount'] for group in filtered for item in group))}")
    if not filtered:
        st.info('No payments match these filters.')
    page_size = 20
    pages = max(1, (len(filtered) + page_size - 1) // page_size)
    page_key = f'pending_current_page_{kind}'
    filter_signature = (kind, search, branch, sort, start, end)
    if st.session_state.get('pending_page_filter_signature') != filter_signature:
        st.session_state[page_key] = 1
        st.session_state['pending_page_filter_signature'] = filter_signature
    page = max(1, min(pages, st.session_state.get(page_key, 1)))
    st.session_state[page_key] = page
    for index, group in enumerate(filtered[(page-1)*page_size:page*page_size]):
        first = group[0]
        total = sum(item['amount'] for item in group)
        profile = first['profile']
        ready = [item for item in group if bank_ready(item)]
        missing_count = len(group) - len(ready)
        missing = [label for field,label in [('BNF_NAME','beneficiary name'),('BENE_ACC_NO','account number'),('BENE_IFSC','IFSC')]
                   if any(not str(item['profile'].get(field) or '').strip() for item in group)]
        configured = bool(ready)
        signature = '|'.join(f"{item['trip']['request_number']}:{item['trip'].get('updated_at')}:{item['status']}" for item in group)
        key = hashlib.sha256((kind + signature).encode()).hexdigest()[:16]
        open_key = f'pending_open_{key}'
        expanded = st.session_state.get(open_key, False)
        with st.container(key=f'pending_card_{key}'):
            arrow, identity, figure, action = st.columns([.35,4.1,2.5,1.65], gap='small', vertical_alignment='center')
            arrow.button('', icon=':material/keyboard_arrow_down:' if expanded else ':material/chevron_right:',
                         key=f'pending_expand_{key}', help='Collapse trips' if expanded else 'View trips',
                         on_click=st.session_state.update, args=({open_key:not expanded},))
            last_trip = max(str(item['trip'].get('trip_date') or '')[:10] for item in group)
            try:
                last_trip = pd.Timestamp(last_trip).strftime('%d %b %Y')
            except (ValueError, TypeError):
                last_trip = 'Not specified'
            identity.markdown(f'<div class="pp-identity"><div class="pp-avatar">{html.escape(first["name"][:1].upper())}</div><div><div class="pp-name">{html.escape(first["name"])}</div><div class="pp-meta">{len(group)} requests · Last entry: {html.escape(last_trip)}</div></div></div>', unsafe_allow_html=True)
            figure.markdown(f'<div class="pp-total"><span>Total {dict(balance="Balance", upi="UPI", billtee="Billtee")[kind]} Amount</span><strong>{format_inr(total)}</strong></div>', unsafe_allow_html=True)
            if missing:
                figure.markdown(f'<div class="pp-missing">{missing_count} trips need {html.escape(", ".join(missing))}</div>', unsafe_allow_html=True)
            if kind == 'balance':
                def matches_bill(bill):
                    source = ledger_transporter_key(bill['transporter_name'])
                    target = ledger_transporter_key(first['name'])
                    return source == target or (len(source) >= 8 and not {source, target} & _EXACT_TRANSPORTER_KEYS and re.findall(r'\d+',source) == re.findall(r'\d+',target)
                        and abs(len(source)-len(target)) <= max(len(source),len(target))*.06
                        and SequenceMatcher(None,source,target).ratio() >= .94)
                matching_bills = [bill for bill in bills if matches_bill(bill)]
                if action.button('Print Bill', icon=':material/print:', key=f'pending_print_{key}',
                    disabled=not matching_bills, help='View saved RTGS submission bills for this transporter' if matching_bills else 'A bill is created after trips are sent to RTGS', use_container_width=True):
                    view_balance_bills(matching_bills, store, user)
            if not expanded:
                continue
            st.caption('Each trip uses its saved beneficiary. Confirmed balances replace the covered historical trips only in this tab; they are not individual trips. Missing bank details remain pending.')
            if missing_count:
                st.warning(f'{missing_count} trips have incomplete bank details. Complete those trip records before sending them.')
            rows = []
            by_number = {}
            selected_key = f'pending_selected_{key}'
            toggle_key = f'pending_select_all_{key}'
            generation_key = f'pending_selection_generation_{key}'
            selected_numbers = set(st.session_state.get(selected_key, set()))
            for item in group:
                trip = item['trip']; number = trip['request_number']; by_number[number] = trip
                rows.append({'Select':number in selected_numbers, 'Record':number, 'Date':trip.get('trip_date'),
                    'Branch':canonical_branch(trip.get('branch')), 'Route':f"{trip.get('from_location') or ''} → {trip.get('to_location') or ''}",
                    'Vehicle No.':trip.get('vehicle_number'), 'LR No.':data(trip.get('dtr_data')).get('LR No.',''),
                    'Beneficiary':item['profile'].get('BNF_NAME',''), 'Account':item['profile'].get('BENE_ACC_NO',''),
                    'IFSC':item['profile'].get('BENE_IFSC',''), 'Bank details':'Complete' if bank_ready(item) else 'Missing',
                    'Invoice No.':trip.get('invoice_number'), 'Freight':amount(trip.get('transporter_freight')),
                    'Paid':amount(trip.get('total_advance')), dict(balance='Balance', upi='UPI', billtee='Billtee')[kind]:item['amount'], 'Status':item['status'], 'Details':trip.get('notes','') if trip.get('_confirmed_balance') else (f"Credit applied: {format_inr(trip['_balance_credit_applied'])}" if trip.get('_balance_credit_applied') else '')})
            request_numbers = tuple(by_number)
            st.session_state.setdefault(toggle_key, bool(request_numbers) and all(number in selected_numbers for number in request_numbers))
            select_col, select_label_col = st.columns([.055, .945], gap='small')
            select_col.checkbox('Select all', key=toggle_key, label_visibility='collapsed',
                help='Select or deselect all trips in this group',
                on_change=set_group_selection, args=(selected_key, toggle_key, generation_key, request_numbers))
            select_label_col.caption('Select all')
            frame = pd.DataFrame(rows)
            editor_key = f'pending_selection_{key}_{st.session_state.get(generation_key, 0)}'
            edited = st.data_editor(frame, hide_index=True, width='stretch',
                disabled=[col for col in frame if col != 'Select'], key=editor_key,
                on_change=sync_group_selection, args=(selected_key, toggle_key, editor_key, request_numbers))
            with st.container(key=f'pending_submit_{key}'):
                send = st.button('Send selected for RTGS', type='primary', disabled=not configured,
                    key=f'pending_send_{key}')
            if send:
                selected = {row['Record']:({'updated_at':by_number[row['Record']].get('updated_at'), 'amount':row['Balance']} if kind == 'balance' else by_number[row['Record']].get('updated_at'))
                            for row in edited.to_dict('records') if row['Select'] and row['Status'] == 'Pending' and row['Bank details'] == 'Complete'}
                send_reviewed_group(selected, kind, user, store)
    if pages > 1:
        numbers = sorted({1, pages, *range(max(1,page-2), min(pages,page+2)+1)})
        slots = []
        previous = None
        for number in numbers:
            if previous is not None and number - previous > 1:
                slots.append(None)
            slots.append(number)
            previous = number
        with st.container(key='pending_pagination'):
            columns = st.columns([1.4, *([.55] * len(slots)), 1.4], vertical_alignment='center')
            columns[0].button('← Prev', disabled=page == 1, key=f'pending_prev_{kind}',
                              on_click=st.session_state.update, args=({page_key:page-1},))
            for column, number in zip(columns[1:-1], slots):
                if number is None:
                    column.markdown('…')
                else:
                    column.button(str(number), type='primary' if number == page else 'secondary',
                                  key=f'pending_page_number_{kind}_{number}',
                                  on_click=st.session_state.update, args=({page_key:number},))
            columns[-1].button('Next →', disabled=page == pages, key=f'pending_next_{kind}',
                               on_click=st.session_state.update, args=({page_key:page+1},))
