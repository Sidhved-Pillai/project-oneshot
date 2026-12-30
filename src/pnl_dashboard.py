"""Daily P&L dashboard and drill-downs sharing the report accounting pipeline."""
import datetime as dt
import math
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

from .sid_dashboard import data, date_value, esc, icon, PATHS
from .branch_names import canonical_branch
from .expense_linking import link_expenses_to_trips
from .expense_periods import allocate_expenses_for_period
from .number_format import format_inr
from .operational_dates_v2 import OPERATIONS_START

DASHBOARD_USERS = {'Sid', 'Vinod', 'Nikhil'}
PATHS.update({
    'truck': '<path d="M2 5h12v13H2zM14 10h4l4 5v3h-8"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="19" r="2"/>',
    'trend': '<path d="m3 18 6-6 4 3 8-10M15 5h6v6"/>',
})
EXPENSE_LABELS = {'Extra Exp': 'Route / extra expenses', 'Passing Exp': 'Passing expense',
                  'Bill Discounting': 'Bill discounting', 'R & M': 'Repair & Maintenance',
                  'UPI': 'UPI / route expense'}


def period_model(rows, start, end, pnl_builder, *, include_details=True):
    active = [r for r in rows
              if not r.get('is_archived') and r.get('status') != 'Cancelled']
    all_trips = [r for r in active if r.get('report_scope') != 'Expense']
    trips = [dict(r, dtr_data=data(r.get('dtr_data'))) for r in all_trips
             if (day := date_value(r.get('trip_date'))) and start <= day <= end]
    expenses = link_expenses_to_trips([r for r in active if r.get('report_scope') == 'Expense'], all_trips)
    expenses = allocate_expenses_for_period(
        [{**r, 'categories': data(r.get('dtr_data')).get('categories', {})} for r in expenses], start, end)
    report = pnl_builder(trips, expenses)
    total = next((r for r in report if r.get('Branch') == 'Total'), {})
    revenue, expense, profit = (float(total.get(k) or 0) for k in ('Total Revenue', 'Expense', 'Profit'))
    model = {'revenue': revenue, 'expense': expense, 'profit': profit,
             'margin': profit / revenue * 100 if revenue else 0,
             'entry_count': len(trips) + len(expenses), 'direct_count': len(expenses),
             'report': report, 'start': start, 'end': end}
    if not include_details:
        return model
    revenue_rows, expense_rows = [], []
    for row in trips + expenses:
        is_expense = row.get('report_scope') == 'Expense'
        dtr = data(row.get('dtr_data'))
        common = {'Record': row.get('request_number', ''), 'Date': str(date_value(row.get('trip_date')) or ''),
                  'Branch': canonical_branch(row.get('branch')) or 'Not specified',
                  'Vehicle No.': row.get('vehicle_number') or '',
                  'Invoice No.': dtr.get('Invoice No.') or row.get('invoice_number') or '',
                  'From – To': ' → '.join(str(v or '') for v in (row.get('from_location'), row.get('to_location'))),
                  'Placed By': row.get('vehicle_placed_by') or dtr.get('Vehicle Placed By') or row.get('created_by') or '',
                  'Remarks': row.get('notes') or dtr.get('Remark') or ''}
        # Ask the same builder for each contributing source, never count advances twice.
        single = pnl_builder([] if is_expense else [row], [row] if is_expense else [])
        subtotal = next((r for r in single if r.get('Branch') == 'Total'), {})
        if not is_expense:
            revenue_rows.append({**common, 'Revenue': float(subtotal.get('Total Revenue') or 0)})
        for key, amount in subtotal.items():
            if key in {'Branch', 'Revenue-Own', 'Revenue OS', 'Total Revenue', 'Expense', 'Profit'}:
                continue
            if isinstance(amount, (int, float)) and amount:
                expense_rows.append({**common, 'Expense Type': EXPENSE_LABELS.get(key, key), 'Amount': float(amount),
                                     'Source': 'Direct Expense' if is_expense else 'Trip'})
    # Report rounds after grouping; reconcile fractional period allocations to its cents.
    for entries, field, target in ((revenue_rows, 'Revenue', revenue), (expense_rows, 'Amount', expense)):
        if entries:
            difference = round(target - math.fsum(r[field] for r in entries), 2)
            if difference:
                entries[-1][field] = round(entries[-1][field] + difference, 2)
    entry_rows = {}
    for row in revenue_rows + expense_rows:
        key = row['Record']
        entry = entry_rows.setdefault(key, {**row, 'Revenue': 0.0, 'Amount': 0.0})
        entry['Revenue'] += row.get('Revenue', 0.0)
        entry['Amount'] += row.get('Amount', 0.0)
    return {**model, 'entry_rows': list(entry_rows.values()),
            'revenue_rows': revenue_rows, 'expense_rows': expense_rows}


STYLE = '''<style>
.st-key-pnl_dashboard{color:#0b1647}.pnl-title{display:flex;align-items:center;gap:20px;margin:14px 0 22px}.pnl-title>span,.pnl-card-icon{display:grid;place-items:center;flex-shrink:0;width:74px;height:74px;border-radius:23px;background:linear-gradient(135deg,#f0f7ff,#dfeaff);color:#0064ff}.pnl-title svg{width:43px;height:43px}.pnl-title h1{font-size:36px!important;padding:0!important;margin:0!important}.pnl-title p{color:#4a5883;margin:0;font-size:17px}
[class*="st-key-plcard_"]{min-width:0}
[class*="st-key-plcard_"] button{width:100%!important;min-height:165px!important;display:flex!important;align-items:center!important;gap:18px!important;padding:24px!important;border:1px solid #cdddff!important;border-radius:26px!important;background:linear-gradient(125deg,#fbfdff,#dfeaff)!important;text-align:left!important;color:#005aff!important;box-shadow:0 5px 14px #165af00a!important}
[class*="st-key-plcard_"] button [data-testid="stMarkdownContainer"]{flex:1;min-width:0;text-align:left}
[class*="st-key-plcard_"] button p{font-size:19px!important;font-weight:650!important;color:#101747!important;line-height:1.4!important;margin:0!important}
[class*="st-key-plcard_"] button p+p{margin-top:10px!important}
[class*="st-key-plcard_"] button strong{display:block;font-size:clamp(24px,2.5vw,42px)!important;color:inherit;font-weight:800!important;line-height:1.3!important;overflow-wrap:anywhere}
[class*="st-key-plcard_"] button::before{content:'';flex:0 0 64px;height:64px;border-radius:19px;background-color:#e1ecff;background-repeat:no-repeat;background-position:center;background-size:40px}
[class*="st-key-plcard_"] button::after{content:'→';flex:0 0 36px;height:36px;display:grid;place-items:center;align-self:center;border:1px solid #d8e4ff;border-radius:50%;background:#ffffffc9;font-size:25px;line-height:1;color:inherit}
.st-key-plcard_revenue button strong{color:#005aff!important}.st-key-plcard_expense button strong{color:#4312a8!important}.st-key-plcard_profit button strong{color:#087b12!important}.st-key-plcard_expense button{background:linear-gradient(125deg,#fcfaff,#e9e1ff)!important;border-color:#d8c8ff!important;color:#4312a8!important}.st-key-plcard_expense button::before{background-color:#e9deff}
.st-key-plcard_profit button{background:linear-gradient(125deg,#fcfffc,#e5f9e4)!important;border-color:#cceacc!important;color:#087b12!important}.st-key-plcard_profit button::before{background-color:#e0fbdc}.st-key-plcard_profit.pl-loss button strong{color:#c12646!important}
[class*="st-key-plcard_"] button:hover{box-shadow:0 6px 22px #0064ff22!important}[class*="st-key-plcard_"] button:focus-visible,[class*="st-key-plmini_"] button:focus-visible{outline:3px solid #0064ff!important;outline-offset:3px}
.st-key-pl_metrics{border:1px solid #e1eaff;border-radius:26px;background:#ffffffb8;padding:22px;margin:24px 0}
[class*="st-key-plmini_"] button{width:100%!important;min-height:105px!important;display:flex!important;align-items:center!important;gap:16px!important;padding:10px 12px!important;background:transparent!important;border:0!important;box-shadow:none!important;text-align:left!important;color:#101747!important}
[class*="st-key-plmini_"] button [data-testid="stMarkdownContainer"]{flex:1;min-width:0;text-align:left}[class*="st-key-plmini_"] button p{font-size:15px!important;line-height:1.4!important;margin:0!important}[class*="st-key-plmini_"] button strong{display:block;font-size:28px!important;font-weight:750!important;overflow-wrap:anywhere}[class*="st-key-plmini_"] button p+p{margin-top:8px!important}
[class*="st-key-plmini_"] button::before{content:'';flex:0 0 34px;height:38px;background-repeat:no-repeat;background-position:center;background-size:32px}[class*="st-key-plmini_"] button:hover{background:#edf4ff!important;border-radius:16px}
.st-key-pl_duplicates{border:1px solid #e1eaff;border-radius:26px;background:linear-gradient(125deg,#fff,#f3f7ff);padding:24px}.pl-dup{display:flex;align-items:center;gap:16px;min-height:95px}.pl-dup svg{width:46px;height:46px;color:#0064ff}.pl-dup h3{font-size:25px!important;padding:0!important;margin:0!important}.pl-dup p{color:#4e5c83;margin:0}.pl-dup-count{background:#e6eeff;border-radius:16px;padding:12px 22px}.pl-dup-count strong{font-size:36px;color:#005aff;display:block}.pl-chip{display:inline-block;padding:12px;border:1px solid #e1eaff;border-radius:13px;background:#fff;color:#18244d;margin:6px;font-weight:600}.st-key-pl_duplicates button{background:linear-gradient(110deg,#238aff,#0054ff);color:white;border:0;border-radius:28px;white-space:nowrap}
[role="dialog"]:has(.pl-dialog-title){width:min(1450px,95vw)!important;max-width:95vw!important;max-height:92dvh;overflow-y:auto;border-radius:25px;background:linear-gradient(120deg,#fff,#f5f8ff)}.pl-dialog-title{display:flex;gap:20px;align-items:center;margin-bottom:24px}.pl-dialog-title svg{width:42px;height:42px;color:#0064ff}.pl-dialog-title h2{font-size:30px!important;padding:0!important;margin:0!important}.pl-dialog-title p{margin:0;color:#52618a}.pl-dialog-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1px solid #dbe5ff;border-radius:20px;margin-bottom:24px;overflow:hidden}.pl-dialog-stats>div{padding:20px;border-right:1px solid #e4ebff}.pl-dialog-stats strong{display:block;font-size:28px;color:#005aff;overflow-wrap:anywhere}.pl-summary{width:100%;border-collapse:collapse}.pl-summary td,.pl-summary th{padding:12px 18px;border:0;border-bottom:1px solid #e4eaff;text-align:left}.pl-summary td:last-child{text-align:right;font-weight:700}.pl-summary th{background:#e6edff}.pl-summary .expense{background:#efe8ff;color:#4312a8}.pl-summary .profit{background:#e7fbe3;color:#087b12}.pl-donut{width:240px;height:240px;margin:35px auto;border-radius:50%;display:grid;place-items:center}.pl-donut>div{background:#f9fbff;border-radius:50%;width:165px;height:165px;display:grid;place-content:center;text-align:center;color:#111b47;font-weight:700}.pl-entry-scroll{overflow-x:auto;border:1px solid #e0e8fc;border-radius:18px;margin:8px 0 16px}.pl-entries{width:100%;border-collapse:collapse;color:#111a40;font-size:15px}.pl-entries th{background:linear-gradient(110deg,#f2f6ff,#e9f0ff);text-align:left;padding:15px 17px;white-space:nowrap;border:0!important}.pl-entries td{padding:16px 17px;border:0!important;border-bottom:1px solid #e7edfa!important;white-space:nowrap}.pl-entries th:last-child,.pl-entries td:last-child{text-align:right}.pl-entries tbody tr:last-child td{border-bottom:0!important}.pl-branch{border-radius:20px;padding:5px 14px;font-weight:650;background:#e3efff;color:#005aff}.pl-branch.purple{background:#eee4ff;color:#4b15bd}.pl-branch.orange{background:#fff0e0;color:#964410}.pl-branch.green{background:#e3f7e7;color:#147d39}[role="dialog"]:has(.pl-dialog-title)>div[style*="padding: 1.5rem 1.5rem 0.75rem"]{display:none!important}[role="dialog"]:has(.pl-expense) .pl-dialog-stats strong{color:#4511a7}[role="dialog"]:has(.pl-direct) .pl-dialog-stats strong{color:#4511a7}.st-key-pl_metrics [data-testid="stColumn"]:not(:last-child){border-right:1px solid #dbe4fa}.st-key-pnl_dashboard [data-testid="stDateInput"] input{background:#fff!important;border:1px solid #dde7ff;border-radius:16px;padding:15px;font-size:17px}.pl-legend{text-align:center;font-size:17px;color:#33436a}
@media(max-width:750px){.pnl-title h1{font-size:27px!important}.pnl-title>span{width:54px;height:54px}.pnl-title p{font-size:14px}[class*="st-key-plcard_"] button{padding:18px!important;min-height:130px!important;gap:12px!important}[class*="st-key-plcard_"] button::before{flex-basis:48px;height:52px;background-size:34px}[class*="st-key-plcard_"] button::after{flex-basis:30px;height:30px;font-size:22px}[class*="st-key-plcard_"] button strong{font-size:clamp(22px,6vw,30px)!important}.pl-card small{font-size:17px}.pl-card{gap:14px;padding-right:30px}.pnl-card-icon{width:58px;height:58px}.pl-card strong{font-size:clamp(21px,6.6vw,30px)}.st-key-pl_metrics{padding:10px}.pl-mini{padding:8px;gap:10px}.pl-mini strong{font-size:23px}.pl-mini small{font-size:13px}.pl-dialog-stats{grid-template-columns:repeat(2,1fr)}.pl-dialog-stats>div{padding:12px}.pl-dialog-stats strong{font-size:20px}.st-key-pl_duplicates{padding:16px}}
</style>'''


def stats(items):
    st.markdown('<div class="pl-dialog-stats">' + ''.join(
        f'<div><span>{esc(label)}</span><strong>{esc(value)}</strong></div>' for label, value in items) + '</div>', unsafe_allow_html=True)


def branch_model(model, branch):
    if branch == 'All Branches':
        return model
    report = next((row for row in model['report'] if row.get('Branch') == branch), {})
    revenue = float(report.get('Total Revenue') or 0)
    expense = float(report.get('Expense') or 0)
    profit = float(report.get('Profit') or 0)
    revenue_rows = [row for row in model['revenue_rows'] if row['Branch'] == branch]
    expense_rows = [row for row in model['expense_rows'] if row['Branch'] == branch]
    entry_rows = [row for row in model['entry_rows'] if row['Branch'] == branch]
    return {
        **model, 'revenue': revenue, 'expense': expense, 'profit': profit,
        'margin': profit / revenue * 100 if revenue else 0,
        'revenue_rows': revenue_rows, 'expense_rows': expense_rows,
        'entry_rows': entry_rows, 'entry_count': len(entry_rows),
        'direct_count': len({row['Record'] for row in expense_rows if row['Source'] == 'Direct Expense'}),
        'report': [report],
    }


def entry_table(model, kind, key):
    entries = model['entry_rows'] if kind == 'entries' else model['revenue_rows'] if kind == 'revenue' else model['expense_rows']
    search, branch = st.columns([3, 1])
    query = search.text_input('Search entries', placeholder='Search invoice, vehicle, route or expense…', label_visibility='collapsed', key=key+'_search').strip().casefold()
    selected = branch.selectbox('Branch', ['All Branches'] + sorted({r['Branch'] for r in entries}), label_visibility='collapsed', key=key+'_branch')
    filtered = [r for r in entries if (selected == 'All Branches' or r['Branch'] == selected)
                and (not query or query in ' '.join(map(str, r.values())).casefold())]
    size = 6
    count = max(1, math.ceil(len(filtered)/size))
    page_key = key+'_page'
    fingerprint = (query, selected)
    if st.session_state.get(key+'_filter') != fingerprint:
        st.session_state[page_key] = 0
        st.session_state[key+'_filter'] = fingerprint
    page = min(st.session_state.get(page_key, 0), count-1)
    columns = (['Record', 'Invoice No.', 'Branch', 'Vehicle No.', 'From – To', 'Placed By', 'Revenue'] if kind == 'revenue'
               else ['Date', 'Branch', 'Expense Type', 'Vehicle No.', 'Amount', 'Remarks', 'Record', 'Source'])
    if kind == 'entries':
        columns = ['Record', 'Date', 'Branch', 'Vehicle No.', 'From – To', 'Revenue', 'Amount']
    money_field = 'Revenue' if kind == 'revenue' else 'Amount'
    def cell(row, column):
        value = row.get(column, '')
        if column in {'Revenue', 'Amount'}:
            return format_inr(value)
        if column == 'Branch':
            color = {'Wada':'blue','Pune':'purple','Vadodara':'orange','Andheri':'green'}.get(value,'blue')
            return f'<span class="pl-branch {color}">{esc(value)}</span>'
        return esc(value)
    st.markdown('<div class="pl-entry-scroll"><table class="pl-entries"><thead><tr>'
                + ''.join(f'<th>{esc(c)}</th>' for c in columns) + '</tr></thead><tbody>'
                + ''.join('<tr>'+''.join(f'<td>{cell(row,c)}</td>' for c in columns)+'</tr>'
                          for row in filtered[page*size:(page+1)*size])
                + ('<tr><td colspan="8">No entries match these filters.</td></tr>' if not filtered else '')
                + '</tbody></table></div>', unsafe_allow_html=True)
    footer, controls = st.columns([3, 2])
    footer.caption(f'Showing {page*size+1 if filtered else 0}–{min((page+1)*size,len(filtered))} of {len(filtered)} entries')
    with controls:
        prev, label, nxt = st.columns([1,2,1])
        if prev.button('‹', disabled=page == 0, key=key+'_prev'):
            st.session_state[page_key] = page-1
            st.rerun(scope='fragment')
        label.markdown(f'<div style="text-align:center;padding:8px;color:#005aff">{page+1} / {count}</div>', unsafe_allow_html=True)
        if nxt.button('›', disabled=page+1 == count, key=key+'_next'):
            st.session_state[page_key] = page+1
            st.rerun(scope='fragment')


@st.dialog('P&L details', width='large', dismissible=True, on_dismiss='ignore')
def show_details(model, kind, day_label):
    st.markdown(STYLE, unsafe_allow_html=True)
    titles = {'revenue': 'Revenue', 'expense': 'Expenses', 'profit': 'Profit & Loss', 'margin': 'Profit Margin',
              'entries': 'Total Entries', 'direct': 'Direct Expenses', 'month': 'P&L — Month to Date'}
    st.markdown(f'<div class="pl-dialog-title pl-{kind}">{icon("truck" if kind == "revenue" else "layers" if kind in {"expense","direct"} else "trend")}<div><h2>{titles[kind]}</h2><p>{esc(day_label)}</p></div></div>', unsafe_allow_html=True)
    from .dialog_browser import explicit_close_script
    import streamlit.components.v1 as components
    components.html(explicit_close_script(), height=0)
    expense_entries = len({r['Record'] for r in model['expense_rows']})
    if kind == 'revenue':
        stats([('Total Revenue',format_inr(model['revenue'])),('Total Entries',len(model['revenue_rows'])),
               ('Branches',len({r['Branch'] for r in model['revenue_rows']})),('Avg. Revenue / Entry',format_inr(model['revenue']/len(model['revenue_rows']) if model['revenue_rows'] else 0))])
        entry_table(model, 'revenue', 'pl_revenue')
    elif kind == 'entries':
        stats([('Total Entries', model['entry_count']), ('Trip Entries', len(model['revenue_rows'])),
               ('Direct Expenses', model['direct_count']), ('Profit / Loss', format_inr(model['profit']))])
        entry_table(model, 'entries', 'pl_all_entries')
    elif kind in {'expense','direct'}:
        display = model
        if kind == 'direct':
            display = {**model, 'expense_rows':[r for r in model['expense_rows'] if r['Source'] == 'Direct Expense']}
        amount = math.fsum(r['Amount'] for r in display['expense_rows'])
        stats([('Total Expenses',format_inr(amount)),('Expense Entries',len({r['Record'] for r in display['expense_rows']})),
               ('Branches',len({r['Branch'] for r in display['expense_rows']})),('% of Revenue',f'{amount/model["revenue"]*100:.1f}%' if model['revenue'] else '—')])
        entry_table(display, 'expense', 'pl_'+kind)
    else:
        summary_stats = st.empty()
        view_control, branch_control = st.columns([3, 1], vertical_alignment='center')
        branches = sorted({row['Branch'] for row in model['report'] if row.get('Branch') != 'Total'})
        selected_branch = branch_control.selectbox(
            'Branch', ['All Branches', *branches], key='pl_summary_branch_' + kind,
            label_visibility='collapsed',
        )
        model = branch_model(model, selected_branch)
        expense_entries = len({r['Record'] for r in model['expense_rows']})
        with summary_stats.container():
            stats([('Total Revenue',format_inr(model['revenue'])),('Total Expenses',format_inr(model['expense'])),
                   ('Profit / Loss',format_inr(model['profit'])),('Profit Margin',f'{model["margin"]:.1f}%')])
        tab = view_control.radio('Detail view', ['P&L Summary',f'Revenue Entries ({len(model["revenue_rows"])})', f'Expense Entries ({expense_entries})'], horizontal=True, label_visibility='collapsed', key='pl_detail_view_'+kind)
        if tab.startswith('Revenue'):
            entry_table(model,'revenue','pl_summary_revenue')
        elif tab.startswith('Expense'):
            entry_table(model,'expense','pl_summary_expense')
        else:
            left, right = st.columns([1.2,1])
            totals = defaultdict(float)
            for row in model['expense_rows']:
                totals[row['Expense Type']] += row['Amount']
            left.markdown('<table class="pl-summary"><tr><th>Particulars</th><th>Amount (₹)</th></tr>'
                + f'<tr><td>Revenue (Total)</td><td>{format_inr(model["revenue"])}</td></tr><tr class="expense"><td colspan="2">Expenses</td></tr>'
                + ''.join(f'<tr><td>{esc(label)}</td><td>{format_inr(value)}</td></tr>' for label,value in totals.items())
                + f'<tr class="expense"><td>Total Expenses</td><td>{format_inr(model["expense"])}</td></tr><tr class="profit"><td>Profit / Loss</td><td>{format_inr(model["profit"])}</td></tr></table>', unsafe_allow_html=True)
            # A loss cannot be a negative pie slice: show expense coverage, with loss stated explicitly.
            ratio = max(0,min(100,model['margin']))
            right.markdown(f'<div class="pl-donut" style="background:conic-gradient(#97e993 0% {ratio}%,#d7baff {ratio}% 100%)"><div>{format_inr(model["revenue"])}<br>Total Revenue</div></div><p class="pl-legend">Profit / Loss: {format_inr(model["profit"])} ({model["margin"]:.1f}%)<br>Expenses: {format_inr(model["expense"])}</p>', unsafe_allow_html=True)


DASHBOARD_CSS = Path(__file__).with_name('pnl_dashboard.css').read_text(encoding='utf-8')

BRANCHES = ('Andheri', 'Wada', 'Pune', 'Vadodara')
PATHS.update({
    'building': '<path d="M2 22h20M7 22V4a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v18M7 12H4v10m13-7h3v7M10 7h.1m3.9 0h.1M10 11h.1m3.9 0h.1M10 15h.1m3.9 0h.1M11 22v-3h2v3"/>',
    'receipt': '<path d="M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12M14 2v6h6l-6-6m6 6v6M7 8h3m-3 4h9m-9 4h5"/><circle cx="18" cy="18" r="3"/><path d="m20 20 2 2"/>',
})


def activity_and_lr(rows, start, end, *, include_outside_period=True):
    branches = {branch: Counter() for branch in BRANCHES}
    lr_rows = []
    for row in rows:
        if row.get('is_archived') or row.get('status') == 'Cancelled':
            continue
        trip_date = date_value(row.get('trip_date'))
        if row.get('report_scope') == 'Expense' or not trip_date:
            continue
        branch = canonical_branch(row.get('branch')) or 'Not specified'
        if start <= trip_date <= end:
            branches.setdefault(branch, Counter())[row.get('created_by') or 'Not specified'] += 1
        elif not include_outside_period:
            continue
        raw = data(row.get('dtr_data'))
        lr_rows.append({
            'branch': branch,
            'company': row.get('company_name') or raw.get('Compnay Name') or 'Not specified',
            'date': trip_date,
            'received': str(raw.get('LR Status') or '').strip().casefold() == 'received',
            'invoice': row.get('invoice_number') or raw.get('Invoice No.') or '',
            'route': ' – '.join(str(row.get(key) or '') for key in ('from_location', 'to_location')),
            'vehicle': row.get('vehicle_number') or '',
            'freight': row.get('revenue') if row.get('revenue') is not None else raw.get('Revenue'),
        })
    return branches, lr_rows


def branch_label(branch):
    return 'Baroda' if branch == 'Vadodara' else branch


def lr_summary(rows, heading, limit=None):
    received = sum(row['received'] for row in rows)
    total = len(rows)
    share = received / total * 100 if total else 0
    fill = f'conic-gradient(#40c828 0 {share}%, #ffdf37 {share}% 100%)' if total else '#e7ecfa'
    companies = Counter(row['company'] for row in rows if not row['received'])
    counts = ''.join(f'<li><span>{esc(company)}</span><b>{count}</b></li>'
                     for company, count in companies.most_common(limit))
    empty = '<li>No pending LRs</li>' if not counts else ''
    return (f'<div class="pnl-lr-summary"><div class="pnl-ring" style="background:{fill}">'
            f'<div><strong>{received} / {total}</strong><span>LRs Received</span></div></div>'
            f'<div class="pnl-lr-companies"><h3>{esc(heading)}</h3>'
            f'<ul>{counts}{empty}</ul></div></div>')


def operational_title(symbol, title, subtitle):
    return (f'<div class="pnl-operation-title"><span>{icon(symbol)}</span>'
            f'<div><h2>{esc(title)}</h2><p>{esc(subtitle)}</p></div></div>')


@st.dialog('Branch entries', width='medium')
def show_branch(branch, users):
    with st.container(key='pnl_branch_dialog'):
        st.markdown(operational_title('building', f'{branch_label(branch)} Branch',
                    'Entry activity by users for the selected period'), unsafe_allow_html=True)
        st.markdown(f'<div class="pnl-branch-total">{icon("receipt")}<strong>{sum(users.values())}</strong>'
                    '<span>Total Entries</span></div>', unsafe_allow_html=True)
        entries = ''.join(
            f'<li><i aria-hidden="true">{esc(user[:1].upper())}</i><span>{esc(user)}</span>'
            f'<b>{count} {"Entry" if count == 1 else "Entries"}</b></li>'
            for user, count in users.most_common()
        )
        st.markdown(f'<h3>User-wise Entries</h3><ul class="pnl-users">'
                    f'{entries or "<li>No entries in this period.</li>"}</ul>', unsafe_allow_html=True)


@st.dialog('LR status', width='large')
def show_lr(rows, start, end):
    with st.container(key='pnl_lr_dialog'):
        st.markdown(operational_title('receipt', 'LR Status – Pending Records',
                    'Trip records where LR is still pending.'), unsafe_allow_html=True)
        summary = st.empty()
        with st.form('pnl_lr_filters', border=False):
            branch_col, company_col, from_col, to_col, status_col, submit = st.columns(6, vertical_alignment='bottom')
            branch = branch_col.selectbox('Branch', [None, *sorted({row['branch'] for row in rows})],
                                          format_func=lambda value: branch_label(value) if value else 'All Branches',
                                          key='pnl_lr_branch')
            company = company_col.selectbox('Company', [None, *sorted({row['company'] for row in rows})],
                                            format_func=lambda value: value or 'All Companies', key='pnl_lr_company')
            first = from_col.date_input('From Date', start, format='DD/MM/YYYY', key='pnl_lr_from')
            last = to_col.date_input('To Date', end, format='DD/MM/YYYY', key='pnl_lr_to')
            status = status_col.selectbox('LR Status', ['Pending', 'Received', 'All'], key='pnl_lr_status')
            submit.form_submit_button('Apply Filter', type='primary', use_container_width=True)
        if first > last:
            st.warning('From Date must be on or before To Date.')
            return
        filtered = [row for row in rows if first <= row['date'] <= last
                    and (branch is None or row['branch'] == branch)
                    and (company is None or row['company'] == company)]
        summary.markdown(lr_summary(filtered, 'Pending by Company'), unsafe_allow_html=True)
        matches = sorted((row for row in filtered if status == 'All' or row['received'] == (status == 'Received')),
                         key=lambda row: row['date'], reverse=True)
        headers = ['Invoice No.', 'Trip Date', 'From – To', 'Company', 'Vehicle No.', 'Branch', 'Freight (₹)']
        body = ''.join('<tr>' + ''.join(f'<td>{esc(value)}</td>' for value in (
            row['invoice'], row['date'].strftime('%d/%m/%Y'), row['route'], row['company'],
            row['vehicle'], branch_label(row['branch']), format_inr(row['freight']).removeprefix('₹'),
        )) + '</tr>' for row in matches)
        if not body:
            body = '<tr><td colspan="7">No LR records match these filters.</td></tr>'
        title = 'LR Records' if status == 'All' else f'{status} LR Records'
        st.markdown(f'<h3>{title} ({len(matches)})</h3><div class="pnl-lr-table"><table><thead><tr>'
                    + ''.join(f'<th scope="col">{label}</th>' for label in headers)
                    + f'</tr></thead><tbody>{body}</tbody></table></div>', unsafe_allow_html=True)


@st.fragment
def render_pnl_dashboard(user, rows, groups, pnl_builder, review):
    if user not in DASHBOARD_USERS:
        return
    from urllib.parse import quote
    symbols = {'revenue': 'truck', 'expense': 'layers', 'profit': 'trend', 'branch': 'building'}
    glyphs = ''
    for key, name in symbols.items():
        color = '#4312a8' if key == 'expense' else '#087b12' if key == 'profit' else '#0064ff'
        svg = icon(name).replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ').replace('currentColor', color)
        selector = '[class*="st-key-pnl_branch_tile_"]' if key == 'branch' else f'.st-key-pl_open_{key}'
        glyphs += f'{selector} button::before{{background-image:url("data:image/svg+xml,{quote(svg)}")}}'
    st.html(STYLE + '<style>' + DASHBOARD_CSS + glyphs + '</style>')
    today = dt.datetime.now(ZoneInfo('Asia/Kolkata')).date()
    with st.container(key='pnl_dashboard'):
        title, dates = st.columns([3,2], vertical_alignment='center')
        title.markdown(f'<div class="pnl-title"><span>{icon("coins")}</span><div><h1>P&L Dashboard</h1><p>Your daily operational summary from all entries.</p></div></div>', unsafe_allow_html=True)
        date_from_col, date_to_col = dates.columns(2)
        start = date_from_col.date_input('Date From', value=max(today,OPERATIONS_START), min_value=OPERATIONS_START, format='DD/MM/YYYY', key='pnl_dashboard_from')
        end = date_to_col.date_input('Date To', value=max(today,OPERATIONS_START), min_value=OPERATIONS_START, format='DD/MM/YYYY', key='pnl_dashboard_to')
        if start > end:
            st.warning('Date From must be on or before Date To.')
            return
        daily = period_model(rows, start, end, pnl_builder, include_details=False)
        branches, lr_rows = activity_and_lr(rows, start, end, include_outside_period=False)
        if daily['profit'] < 0:
            st.markdown('<style>.st-key-plcard_profit button strong{color:#c12646!important}</style>', unsafe_allow_html=True)
        suffix = 'Today' if start == end == today else start.strftime('%d %b %Y') if start == end else f'{start:%d %b %Y} – {end:%d %b %Y}'
        for col, (kind, label) in zip(st.columns(3), (('revenue', 'Revenue'), ('expense', 'Expenses'), ('profit', 'Profit / Loss'))):
            with col.container(key='plcard_'+kind):
                card_label = f'{label} ({suffix})'
                if kind == 'profit':
                    card_label += f' · {daily["margin"]:.1f}%'
                if st.button(f'{card_label}\n\n**{format_inr(daily[kind])}**',key='pl_open_'+kind,use_container_width=True):
                    show_details(period_model(rows, start, end, pnl_builder), kind, suffix)
        branches_col, lr_col = st.columns([0.93, 1.07])
        with branches_col.container(key='pnl_branches'):
            st.markdown(f'<div class="pnl-section"><span>{icon("building")}</span><h2>Branch-wise Entry Count</h2></div>',
                        unsafe_allow_html=True)
            branch_items = list(branches.items())
            for offset in range(0, len(branch_items), 2):
                for col, (branch, users) in zip(st.columns(2), branch_items[offset:offset + 2]):
                    with col.container(key=f'pnl_branch_tile_{offset}_{branch}'):
                        if st.button(f'{branch_label(branch)}\n\n**{sum(users.values())}**',
                                     key=f'pnl_open_branch_{branch}', use_container_width=True):
                            show_branch(branch, users)
        with lr_col.container(key='pnl_lr'):
            st.markdown(f'<div class="pnl-section"><span>{icon("receipt")}</span><h2>LR Status</h2>'
                        '<div class="pnl-lr-legend"><span>LR Received</span><span>LR Pending</span></div></div>',
                        unsafe_allow_html=True)
            summary, action = st.columns([9, 1], vertical_alignment='center')
            summary.markdown(lr_summary(lr_rows, 'Company-wise Pending LR', limit=3), unsafe_allow_html=True)
            if action.button('→', key='pnl_open_lr', help='View LR status records'):
                for field in ('branch', 'company', 'from', 'to', 'status'):
                    st.session_state.pop(f'pnl_lr_{field}', None)
                _, all_lr_rows = activity_and_lr(rows, start, end)
                show_lr(all_lr_rows, start, end)
        if user == 'Sid':
            copies = [r for group in groups for r in group['duplicates']]
            oldest = min((date_value(r.get('trip_date')) for r in copies if date_value(r.get('trip_date'))),default=None)
            with st.container(key='pl_duplicates'):
                text, number, facts, action = st.columns([3,1.3,3,1.6],vertical_alignment='center')
                text.markdown(f'<div class="pl-dup">{icon("layers")}<div><h3>Duplicate Entries</h3><p>Review potential duplicate records and clean up your data.</p></div></div>',unsafe_allow_html=True)
                number.markdown(f'<div class="pl-dup-count"><strong>{len(copies)}</strong>Potential Duplicates</div>',unsafe_allow_html=True)
                facts.markdown(f'<span class="pl-chip">{len(groups)} Groups</span><span class="pl-chip">{len(copies)} Entries</span><span class="pl-chip">Oldest: {oldest.strftime("%d %b %Y") if oldest else "—"}</span>',unsafe_allow_html=True)
                if action.button('Review Duplicates →',key='dashboard_review_duplicates',use_container_width=True):
                    review(groups)
        st.caption('P&L uses entry dates, saved trip costs and the same direct expense allocations as Generate Reports. ' + ('Duplicate review covers all active records.' if user == 'Sid' else ''))
