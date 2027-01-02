"""Responsive duplicate review for trip entry and workbook publishing."""

from html import escape

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from .audit_view import local_time
from .entry_duplicates import matching_entry_fields, reviewed_entry_versions, trip_data
from .number_format import format_inr

REVIEW_KEY = '_entry_duplicate_review'

FIELDS = (
    ('Date', 'calendar_month'), ('Vehicle No.', 'local_shipping'), ('From – To', 'location_on'),
    ('LR No.', 'article'), ('Freight Amt.', 'currency_rupee'), ('Entered By', 'person'), ('Entry Date', 'schedule'),
)

STYLES = """
<style>
[data-testid="stDialog"]:has(.st-key-entry_dup_dialog) { background: #1b254c88; }
[data-testid="stDialog"]:has(.st-key-entry_dup_dialog) > div {
    align-items: center; padding: 16px 0; background: transparent;
}
[data-testid="stDialog"] [role="dialog"]:has(.st-key-entry_dup_dialog) {
    position: relative; width: min(1208px, calc(100vw - 38px)); max-width: none; min-width: 0;
    max-height: calc(100dvh - 32px); overflow: auto; box-sizing: border-box;
    border-radius: 30px; background: #f7f7ff; color: #101427; box-shadow: 0 22px 48px #11172e59;
}
[role="dialog"]:has(.st-key-entry_dup_dialog) > div:first-child {
    position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
}
[role="dialog"]:has(.st-key-entry_dup_dialog) button[aria-label="Close"] {
    top: 28px; right: 28px; color: #101427;
}
[role="dialog"]:has(.st-key-entry_dup_dialog) > div:nth-child(2) { padding: 20px 28px 30px!important; }
.st-key-entry_dup_dialog,
.st-key-entry_dup_dialog [data-testid="stVerticalBlock"] { gap: 0!important; }
.entry-dup-header { display: flex; align-items: center; gap: 20px; margin-bottom: 28px; padding-right: 44px; }
.entry-dup-icon { display: grid; place-items: center; flex: 0 0 86px; height: 86px;
    background: #fbe4eb; color: #ca0a12; border-radius: 50%; }
.entry-dup-symbol { font: 1.3em "Material Symbols Rounded"; font-feature-settings: "liga"; }
.entry-dup-icon .entry-dup-symbol { font-size: 43px; }
.entry-dup-title, .entry-dup-matching { color: #111426; font-weight: 760; padding: 0; }
.entry-dup-title { font-size: 32px; line-height: 1.12; margin: 0 0 6px; }
.entry-dup-header p { font-size: 20px; margin: 0; color: #222d52; }
.entry-dup-current { display: grid; align-items: center; grid-template-columns: 1.45fr .95fr 1fr 1.35fr 1fr 1fr;
    background: #fbe8ef; border-radius: 17px; padding: 20px 16px; }
.entry-dup-tag { justify-self: start; background: #fad4dc; padding: 9px 12px; margin: 0 8px;
    border-radius: 14px; color: #b50815; font-size: 18px; font-weight: 740; }
.entry-dup-current-item { padding: 0 14px; border-left: 1px solid #e6cdd9; min-width: 0; overflow-wrap: anywhere; }
.entry-dup-tag + .entry-dup-current-item { border-left: 0; }
.entry-dup-current-item small { display: block; font-size: 16px; }
.entry-dup-current-item strong { font-size: 19px; }
.entry-dup-current-item .entry-dup-symbol { display: none; }
.entry-dup-matching { font-size: 24px; margin: 24px 0 16px; }
.entry-dup-grid, .entry-dup-cells {
    display: grid; grid-template-columns: .83fr 1fr 1.38fr .90fr .96fr .85fr 1.33fr; align-items: center;
    min-width: 0; text-align: center;
}
.entry-dup-grid { grid-template-columns: .83fr 1fr 1.38fr .90fr .96fr .85fr 1.33fr 1.05fr;
    background: #dce2fa; padding: 12px 8px; border-radius: 13px 13px 0 0; font-weight: 750; }
[class*="st-key-entry_dup_row_"] {
    border: 1px solid #dce0f7; border-top: 0; padding: 6px 8px;
}
[class*="st-key-entry_dup_row_"] [data-testid="stHorizontalBlock"] { gap: 0; }
[class*="st-key-entry_dup_row_"] [data-testid="stColumn"] { min-width: 0; }
.entry-dup-cells > div { padding: 4px 3px; overflow-wrap: anywhere; }
.entry-dup-cells strong { font-weight: 650; }
.entry-dup-cell-label { display: none; }
.entry-dup-reason { font-size: 13px; color: #354365; margin: 4px 0; overflow-wrap: anywhere; }
[class*="st-key-entry_dup_row_"] button,
.st-key-entry_dup_save button { border-radius: 12px; white-space: nowrap; }
[class*="st-key-entry_dup_row_"] button {
    color: #c80c18; border: 1px solid #ff6069; background: #ffe8ed; min-height: 42px; padding: 0 12px;
}
[class*="st-key-entry_dup_row_"] button:hover { color: #a30712; background: #ffd8e1; border-color: #dd1826; }
[class*="st-key-entry_dup_row_"] [data-testid="stButton"] { display: flex; justify-content: center; }
.st-key-entry_dup_save { margin-top: 28px; }
.st-key-entry_dup_save [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"],
.st-key-entry_dup_continue {
    width: min(373px, 100%)!important; margin-left: auto;
}
.st-key-entry_dup_save button[kind="primary"] {
    background: #087511; box-shadow: none; min-height: 58px; padding: 0 30px; color: white;
}
.st-key-entry_dup_save button p { font-size: 19px; font-weight: 720; }
.st-key-entry_dup_save button [data-testid="stIconMaterial"] { font-size: 26px; }

@media (max-width: 760px) {
    [data-testid="stDialog"]:has(.st-key-entry_dup_dialog) > div { align-items: end; padding: 0; }
    [data-testid="stDialog"] [role="dialog"]:has(.st-key-entry_dup_dialog) {
        width: 100vw; max-height: 91dvh; border-radius: 24px 24px 0 0; margin: 0;
    }
    [role="dialog"]:has(.st-key-entry_dup_dialog) > div:nth-child(2) { padding: 22px 16px 18px!important; }
    [role="dialog"]:has(.st-key-entry_dup_dialog) button[aria-label="Close"] { top: 10px; right: 11px; }
    .entry-dup-header { gap: 12px; margin-bottom: 16px; padding-right: 18px; }
    .entry-dup-icon { flex-basis: 52px; height: 52px; }
    .entry-dup-icon .entry-dup-symbol { font-size: 30px; }
    .entry-dup-title { font-size: clamp(20px, 5.3vw, 27px); }
    .entry-dup-header p { font-size: 14px; line-height: 1.25; }
    .entry-dup-current { display: block; padding: 10px 13px; }
    .entry-dup-tag { display: inline-block; font-size: 13px; margin: 0 0 4px; padding: 6px 9px; }
    .entry-dup-current-item {
        display: grid; grid-template-columns: 18px minmax(70px, auto) 1fr;
        align-items: center; gap: 8px; border: 0; border-bottom: 1px solid #ead4df; padding: 5px 0;
    }
    .entry-dup-current-item:last-child { border-bottom: 0; }
    .entry-dup-current-item small { font-size: 13px; }
    .entry-dup-current-item strong { text-align: right; font-size: 14px; }
    .entry-dup-current-item .entry-dup-symbol { display: inline; color: #49567c; font-size: 17px; }
    .entry-dup-matching { font-size: 20px; margin: 14px 0 10px; }
    .entry-dup-grid { display: none; }
    [class*="st-key-entry_dup_row_"] {
        border: 1px solid #dce0f7; border-radius: 13px; padding: 8px 9px; margin-bottom: 9px;
    }
    [class*="st-key-entry_dup_row_"] [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap; align-items: center; gap: 6px;
    }
    [class*="st-key-entry_dup_row_"] [data-testid="stColumn"]:first-child { flex: 1 1 auto; }
    [class*="st-key-entry_dup_row_"] [data-testid="stColumn"]:last-child { flex: 0 0 auto; width: auto; }
    .entry-dup-cells { grid-template-columns: auto 1fr; text-align: left; gap: 2px 7px; }
    .entry-dup-cells > div { grid-column: span 2; padding: 0; font-size: 12px; line-height: 1.35; }
    .entry-dup-cells .entry-dup-cell-date { grid-column: 1; }
    .entry-dup-cells .entry-dup-cell-entered { grid-column: 2; grid-row: 1; }
    .entry-dup-cells .entry-dup-cell-created { display: none; }
    .entry-dup-cell-label { display: inline; color: #485577; margin-right: 5px; }
    [class*="st-key-entry_dup_row_"] button { min-height: 44px; padding: 0 7px; border-radius: 9px; }
    [class*="st-key-entry_dup_row_"] button p { font-size: 13px; }
    .st-key-entry_dup_save { margin-top: 12px; }
    .st-key-entry_dup_save [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"],
    .st-key-entry_dup_continue { width: 100%!important; }
    .st-key-entry_dup_save [data-testid="stButton"], .st-key-entry_dup_save button { width: 100%; }
    .st-key-entry_dup_save button[kind="primary"] { min-height: 45px; padding: 0 8px; }
    .st-key-entry_dup_save button p { font-size: 15px; }
}
</style>
"""


def _values(row):
    data = trip_data(row)
    date = row.get('trip_date')
    created = local_time(row['created_at']) if row.get('created_at') else None
    freight = row.get('revenue')
    route = f"{row.get('from_location') or data.get('From') or '—'} → {row.get('to_location') or data.get('To') or '—'}"
    return (
        date.strftime('%d/%m/%Y') if date else '—', row.get('vehicle_number') or '—', route,
        row.get('lr_number') or data.get('LR No.') or '—', format_inr(freight, 0) if freight is not None else '—',
        row.get('created_by') or '—', created.strftime('%d/%m/%Y, %I:%M %p').replace(', 0', ', ') if created else '—',
    )


def _invoice_number(row):
    return row.get('invoice_number') or trip_data(row).get('Invoice No.') or '—'


def _current_summary(payload):
    cells = ''.join(
        f'<div class="entry-dup-current-item"><span class="entry-dup-symbol" aria-hidden="true">{icon}</span>'
        f'<small>{label}</small><strong>{escape(str(value))}</strong></div>'
        for (label, icon), value in zip(FIELDS[:5], _values(payload))
    )
    st.html(f'<div class="entry-dup-current"><div class="entry-dup-tag">Current Entry (New)</div>{cells}</div>'
            f'<p class="entry-dup-reason">Current invoice no. <strong>{escape(str(_invoice_number(payload)))}</strong></p>')


def _saved_summary(row, fields):
    classes = ['date', 'vehicle', 'route', 'lr', 'freight', 'entered', 'created']
    cells = ''.join(
        f'<div class="entry-dup-cell-{kind}"><span class="entry-dup-cell-label">{label}:</span>'
        f'<strong>{escape(str(value))}</strong></div>'
        for kind, (label, _), value in zip(classes, FIELDS, _values(row))
    )
    reason = ''
    if fields:
        reason = f'<p class="entry-dup-reason">Matched on <strong>{" and ".join(fields)}</strong>'
        if 'Invoice No.' in fields:
            reason += f' · Saved invoice no. <strong>{escape(str(_invoice_number(row)))}</strong>'
        reason += '</p>'
    st.html(f'<div class="entry-dup-cells">{cells}</div>{reason}')


def _dismiss_review():
    st.session_state.pop(REVIEW_KEY, None)


@st.dialog('Possible Duplicate Entry', width='large', on_dismiss=_dismiss_review)
def review_entry_duplicates(store, user, continue_save):
    review = st.session_state.get(REVIEW_KEY)
    if not review or review['user'] != user or st.session_state.get('authenticated_user') != user:
        return
    payloads, groups = review['payloads'], review['groups']
    count = len(reviewed_entry_versions(groups))
    message = (f'We found {count} existing records that match this entry.' if count != 1
               else 'We found 1 existing record that matches this entry.')
    if not count:
        message = 'The matching records have been removed.'
    with st.container(key='entry_dup_dialog'):
        st.html(STYLES)
        st.html(
            '<div class="entry-dup-header"><span class="entry-dup-icon" aria-hidden="true">'
            '<span class="entry-dup-symbol">filter_none</span></span><div>'
            '<h2 class="entry-dup-title">Possible Duplicate Entry</h2>'
            f'<p>{message}</p></div></div>'
        )
        for index, rows in (groups or {0: []}).items():
            _current_summary(payloads[index])
            st.html(f'<h3 class="entry-dup-matching">Matching Records ({len(rows)})</h3>')
            if rows:
                headings = ''.join(f'<div>{label}</div>' for label, _ in FIELDS)
                st.html(f'<div class="entry-dup-grid">{headings}<div>Action</div></div>')
            for row in rows:
                number = row['request_number']
                with st.container(key=f'entry_dup_row_{index}_{number}'):
                    details, action = st.columns([7.25, 1.05], vertical_alignment='center')
                    with details:
                        _saved_summary(row, matching_entry_fields(payloads[index], row, user))
                    if action.button('Remove', icon=':material/delete:', key=f'entry_dup_remove_{index}_{number}'):
                        try:
                            review['groups'] = store.remove_entry_duplicate(payloads, number, row['updated_at'], user)
                        except ValueError as exc:
                            st.error(str(exc))
                        except SQLAlchemyError:
                            st.error('Could not remove the record. Please try again.')
                        else:
                            st.rerun()
        with st.container(key='entry_dup_save'):
            preview_only = review.get('preview_only', False)
            label = 'Continue Editing' if preview_only else 'Continue and Save Anyway'
            if st.button(label, icon=':material/check:', type='primary', width='stretch', key='entry_dup_continue'):
                if preview_only:
                    _dismiss_review()
                    st.rerun()
                else:
                    continue_save(reviewed_entry_versions(groups))
