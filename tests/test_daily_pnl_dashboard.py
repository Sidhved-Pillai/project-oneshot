import datetime as dt
import math
from streamlit.testing.v1 import AppTest
from src.pnl_dashboard import branch_model, period_model
from src.pnl_report import branch_pnl_summary

DAY = dt.date(2026,11,13)


def records():
    return [dict(request_number='T1', report_scope='Both', trip_date=DAY, branch='Wada',
                 ownership_type='Outside', revenue=20000, transporter_freight=12000, dtr_data={}),
            dict(request_number='T2', report_scope='Both', trip_date=DAY, branch='Pune',
                 ownership_type='Own', revenue=10000, diesel_advance=2000, upi=500,
                 dtr_data={'Toll Expense':100}),
            dict(request_number='E1', report_scope='Expense', trip_date=DAY, branch='Andheri',
                 dtr_data={'categories':{'Salary':1000,'Interest':100}}),
            dict(request_number='E2', report_scope='Expense', trip_date=DAY-dt.timedelta(days=20), branch='Wada',
                 dtr_data={'categories':{'Insurance':300},'periods':{'Insurance':{'start':'2026-11-01','end':'2026-11-30'}}})]


def test_daily_and_mtd_reconcile_to_report_and_drilldown():
    model = period_model(records(),DAY,DAY,branch_pnl_summary)
    assert model['revenue'] == 30000
    assert model['expense'] == 15710
    assert model['profit'] == 14290
    assert model['entry_count'] == 4 and model['direct_count'] == 2
    assert math.fsum(r['Amount'] for r in model['expense_rows']) == model['expense']
    assert sum(r['Revenue'] for r in model['revenue_rows']) == model['revenue']
    assert {r['Source'] for r in model['expense_rows']} == {'Trip','Direct Expense'}
    month=period_model(records(),DAY.replace(day=1),DAY,branch_pnl_summary)
    assert month['expense'] == 15830


def test_summary_branch_selection_reconciles_cards_and_entries():
    model = period_model(records(), DAY, DAY, branch_pnl_summary)
    pune = branch_model(model, 'Pune')
    assert pune['revenue'] == 10000
    assert pune['expense'] == 2625
    assert pune['profit'] == 7375
    assert pune['margin'] == 73.75
    assert len(pune['revenue_rows']) == 1
    assert all(row['Branch'] == 'Pune' for row in pune['expense_rows'])
    assert branch_model(model, 'All Branches') is model


def test_archived_cancelled_and_other_dates_excluded():
    rows=records()
    rows += [{**rows[0],'is_archived':True},{**rows[0],'status':'Cancelled'},
             {**rows[0],'trip_date':DAY+dt.timedelta(days=1)}]
    assert period_model(rows,DAY,DAY,branch_pnl_summary)['revenue'] == 30000


def test_zero_and_loss_are_finite():
    assert period_model([],DAY,DAY,branch_pnl_summary)['margin'] == 0
    m=period_model([records()[2]],DAY,DAY,branch_pnl_summary)
    assert m['profit'] == -1100 and m['revenue'] == 0


def app(user="Vinod"):
    from tests.test_daily_pnl_dashboard import records
    from src.pnl_dashboard import render_pnl_dashboard
    from src.pnl_report import branch_pnl_summary
    rows = [
        {**row, 'created_by': 'Shyam', 'company_name': 'Test Company',
         'dtr_data': {**row['dtr_data'], 'LR Status': 'Received' if index == 0 else 'Pending'}}
        for index, row in enumerate(records())
    ]
    render_pnl_dashboard(user, rows, [], branch_pnl_summary, lambda groups:None)


def test_all_widgets_and_popups_render_without_database():
    ui=AppTest.from_function(app).run()
    assert not ui.exception
    assert {widget.label for widget in ui.date_input} == {'Date From', 'Date To'}
    for key in ['pl_open_revenue', 'pl_open_expense', 'pl_open_profit']:
        ui.button(key=key).click().run()
        assert not ui.exception
        assert any('class="pl-dialog-title' in m.value for m in ui.markdown)


def test_dashboard_range_and_invalid_dates():
    ui = AppTest.from_function(app).run()
    ui.date_input(key='pnl_dashboard_from').set_value(DAY).run()
    ui.date_input(key='pnl_dashboard_to').set_value(DAY + dt.timedelta(days=1)).run()
    assert not ui.exception
    assert any('13 Nov 2026 – 14 Nov 2026' in b.label for b in ui.button)
    ui.date_input(key='pnl_dashboard_to').set_value(DAY - dt.timedelta(days=1)).run()
    assert any('Date From must be on or before Date To.' in w.value for w in ui.warning)


def test_unknown_ownership_matches_report_instead_of_inventing_revenue():
    row={**records()[0],'ownership_type':''}
    model=period_model([row],DAY,DAY,branch_pnl_summary)
    assert model['revenue']==sum(r['Revenue'] for r in model['revenue_rows'])==0


def test_dashboard_duplicate_access_is_sid_only(tmp_path):
    import pytest
    from src.request_store import RequestStore
    from tests.test_sid_dashboard import seed, finder
    store=RequestStore(f'sqlite:///{tmp_path / "access.db"}')
    for user in ('Vinod','Nikhil'):
        ids=seed(store)
        versions={i:str(store.get(i)['updated_at']) for i in ids}
        with pytest.raises(ValueError, match='Only Sid'):
            store.delete_duplicate_copies([ids[-1]],versions,user,finder())
        assert not store.get(ids[-1])['is_archived']


def test_duplicates_section_only_rendered_for_sid():
    for user in ('Sid', 'Vinod', 'Nikhil'):
        ui = AppTest.from_function(app, args=(user,)).run()
        assert not ui.exception
        assert any(b.key == 'dashboard_review_duplicates' for b in ui.button) == (user == 'Sid')
        assert len([b for b in ui.button if b.key.startswith('pl_open_')]) == 3


def test_branch_count_uses_trip_dates_and_excludes_direct_expenses():
    from src.pnl_dashboard import activity_and_lr

    start = dt.date(2026, 12, 1)
    end = dt.date(2026, 12, 15)
    trip = dict(branch='Andheri', report_scope='Both', created_by='Shyam', trip_date=start)
    rows = [
        {**trip, 'created_at': '2026-12-16T00:00:00+00:00'},
        {**trip, 'created_by': 'Manish', 'trip_date': end},
        {**trip, 'trip_date': start - dt.timedelta(days=1), 'created_at': start},
        {**trip, 'trip_date': end + dt.timedelta(days=1), 'created_at': end},
        {**trip, 'report_scope': 'Expense', 'created_at': start},
        {**trip, 'trip_date': None, 'created_at': start},
        {**trip, 'is_archived': True},
        {**trip, 'status': 'Cancelled'},
    ]

    branches, lr_rows = activity_and_lr(rows, start, end)

    assert branches['Andheri'] == {'Shyam': 1, 'Manish': 1}
    assert len([row for row in lr_rows if start <= row['date'] <= end]) == 2
    assert len(lr_rows) == 4  # LR filters can expand beyond the dashboard dates.


def test_branch_and_lr_dialogs_use_live_records_and_filters():
    ui = AppTest.from_function(app).run()
    ui.date_input(key='pnl_dashboard_from').set_value(DAY).run()
    ui.date_input(key='pnl_dashboard_to').set_value(DAY).run()
    ui.button(key='pnl_open_branch_Wada').click().run()
    assert not ui.exception
    assert any('Wada Branch' in item.value and 'pnl-operation-title' in item.value for item in ui.markdown)
    assert any('Shyam' in item.value and '1 Entry' in item.value for item in ui.markdown)
    ui.button(key='pnl_open_lr').click().run()
    assert not ui.exception
    assert any('1 / 2' in item.value and 'Test Company' in item.value for item in ui.markdown)
    assert any('Pending LR Records (1)' in item.value for item in ui.markdown)



def lr_app():
    from src.pnl_dashboard import activity_and_lr, show_lr
    from tests.test_daily_pnl_dashboard import DAY, records
    rows = [
        {**row, 'company_name': 'Test Company', 'dtr_data': {'LR Status': 'Received'}}
        for row in records()
    ]
    _, lr_rows = activity_and_lr(rows, DAY, DAY)
    show_lr(lr_rows, DAY, DAY)


def test_lr_filter_form_applies_selected_status_and_branch():
    ui = AppTest.from_function(lr_app).run()
    assert not ui.exception
    assert any('Pending LR Records (0)' in item.value for item in ui.markdown)
    next(widget for widget in ui.selectbox if widget.label == 'LR Status').select('Received')
    next(widget for widget in ui.selectbox if widget.label == 'Branch').select('Wada')
    next(button for button in ui.button if button.label == 'Apply Filter').click().run()
    assert not ui.exception
    assert any('Received LR Records (1)' in item.value for item in ui.markdown)
