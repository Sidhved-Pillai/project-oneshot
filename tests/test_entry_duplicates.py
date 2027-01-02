import datetime as dt

import pytest

from src.entry_duplicates import EntryDuplicateReview, reviewed_entry_versions
from src.request_store import RequestStore


def payload(user, **changes):
    return {
        'created_by': user, 'trip_date': dt.date(2026, 12, 10), 'vehicle_number': 'RJ27GF4351',
        'company_name': 'Asian Paints', 'branch': 'Pune', 'report_scope': 'DTR',
        'from_location': 'Wada', 'to_location': 'Dharwad', 'revenue': 15000,
        'invoice_number': 'INV-1500', 'dtr_data': {'LR No.': 'UTPL-195'},
        **changes,
    }


def capture_matches(callback):
    with pytest.raises(EntryDuplicateReview) as error:
        callback()
    return error.value.groups


def test_review_matches_across_members_then_archives_and_logs(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'review.db'}")
    first = store.create(payload('Ajit'))
    second = store.create(payload('Nikhil', invoice_number='OTHER'))
    store.create(payload('Ajit', report_scope='Expense'))
    candidate = payload('Shyam')
    groups = capture_matches(lambda: store.create_trip(candidate))
    assert set(reviewed_entry_versions(groups)) == {first, second}

    version = reviewed_entry_versions(groups)[first]
    store.update(first, {'revenue': 16000}, edited_by='Ajit')
    with pytest.raises(ValueError, match='changed'):
        store.remove_entry_duplicate([candidate], first, version, 'Shyam')
    refreshed = capture_matches(lambda: store.create_trip(candidate, reviewed_entry_versions(groups)))
    remaining = store.remove_entry_duplicate([candidate], first, reviewed_entry_versions(refreshed)[first], 'Shyam')
    assert set(reviewed_entry_versions(remaining)) == {second}
    assert first not in {row['request_number'] for row in store.dashboard_snapshot()[0]}
    assert store.get(first)['is_archived']
    log = store.list_activity_logs()[0]
    assert (log['user_name'], log['action'], log['request_number']) == ('Shyam', 'Deleted record', first)
    assert 'new_entry_duplicate_removal' in log['details']
    assert store.get(store.create_trip(candidate, reviewed_entry_versions(remaining)))['created_by'] == 'Shyam'


def test_review_rechecks_new_matches_and_respects_record_scope_and_manish_policy(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'scope.db'}")
    other_branch = store.create(payload('Ajit', branch='Wada'))
    own_branch = store.create(payload('Ajit'))
    candidate = payload('Nitish')
    groups = capture_matches(lambda: store.create_trip(candidate))
    assert set(reviewed_entry_versions(groups)) == {own_branch}
    with pytest.raises(ValueError, match='no longer a match'):
        store.remove_entry_duplicate([candidate], other_branch, store.get(other_branch)['updated_at'], 'Nitish')
    newly_added = store.create(payload('Shyam'))
    refreshed = capture_matches(lambda: store.create_trip(candidate, reviewed_entry_versions(groups)))
    assert set(reviewed_entry_versions(refreshed)) == {own_branch, newly_added}

    original = store.create(payload('Manish', branch='Wada'))
    different_lr = payload('Manish', branch='Wada', dtr_data={'LR No.': 'UTPL-999'})
    assert store.create_trip(different_lr)
    assert set(reviewed_entry_versions(capture_matches(
        lambda: store.create_trip(payload('Manish', branch='Wada'))
    ))) == {original}


def test_workbook_can_review_existing_duplicates_before_atomic_publish(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'workbook.db'}")
    candidate = payload('Vijay', branch='Andheri')
    existing = store.create(candidate)
    draft = {'published': False}
    version = store.save_workbook_draft('Vijay', None, draft)
    publish = {'published': True}
    matches = capture_matches(lambda: store.save_workbook_draft(
        'Vijay', version, publish, [candidate], review_approved={},
    ))
    assert store.load_workbook_draft('Vijay') == (version, draft)
    assert set(reviewed_entry_versions(matches)) == {existing}
    store.save_workbook_draft('Vijay', version, publish, [candidate],
                              review_approved=reviewed_entry_versions(matches))
    assert store.load_workbook_draft('Vijay')[1] == publish
    assert len(store.list()) == 2


def test_financial_year_fragments_do_not_match_nitish_entry(tmp_path):
    from src.entry_duplicates import matching_entry_fields, matching_entry_groups

    store = RequestStore(f"sqlite:///{tmp_path / 'year-fragments.db'}")
    invoice = 'KL/U1/2627/00147/148'
    first = store.create(payload('Shyam', invoice_number=invoice, dtr_data={'LR No.': '50856'}))
    store.create(payload('Shyam', invoice_number='SDF/26-27/2187', dtr_data={'LR No.': ''}))
    candidate = payload('Nitish', invoice_number='26-27', dtr_data={'LR No.': '00000010049234'})
    rows = store.dashboard_snapshot(include_payments=False)[0]
    assert matching_entry_groups([candidate], rows, 'Nitish') == {}
    assert store.create_trip(candidate)

    same_invoice = {**candidate, 'invoice_number': f'INV-NEW / {invoice}',
                    'dtr_data': {'LR No.': 'different'}}
    match, = capture_matches(lambda: store.create_trip(same_invoice))[0]
    assert match['request_number'] == first
    assert matching_entry_fields(same_invoice, match, 'Nitish') == ('Invoice No.',)
    assert matching_entry_fields({**same_invoice, 'dtr_data': {'LR No.': '50856'}}, match, 'Nitish') == (
        'Invoice No.', 'LR No.',
    )
