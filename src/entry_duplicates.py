"""Match new trips with active records the member can access."""

import json
import re
from collections import defaultdict

from .access_control_v2 import LIMITED_RECORD_BRANCH
from .access_control import can_view_record
from .branch_names import canonical_branch
from . import invoice_numbers


class EntryDuplicateReview(ValueError):
    def __init__(self, groups):
        super().__init__('Review the matching records before saving.')
        self.groups = groups


def trip_data(row):
    raw = row.get('dtr_data') or {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _identifiers(row, user):
    if row.get('report_scope') == 'Expense' or row.get('company_name') == 'Empty Vehicle':
        return set()
    data = trip_data(row)
    lr = re.sub(r'[^a-z0-9]', '', str(row.get('lr_number') or data.get('LR No.') or '').casefold())
    keys = {('lr', lr)} if lr else set()
    if user != 'Manish' and str(row.get('created_by') or '').strip() != 'Manish':
        invoices = invoice_numbers.invoice_identifier_tokens(row.get('invoice_number') or data.get('Invoice No.'))
        keys.update(('invoice', token) for token in invoices)
    return keys


def matching_entry_fields(payload, row, user):
    """Use the same identifier policy as the save-time duplicate check."""
    fields = {field for field, _ in _identifiers(payload, user) & _identifiers(row, user)}
    return tuple(label for field, label in (('invoice', 'Invoice No.'), ('lr', 'LR No.')) if field in fields)


def matching_entry_groups(payloads, records, user):
    candidate_keys = [_identifiers(payload, user) for payload in payloads]
    entered = set().union(*candidate_keys)
    if not entered:
        return {}
    by_identifier = defaultdict(list)
    branch = LIMITED_RECORD_BRANCH.get(user)
    for row in records:
        if not can_view_record(user, row) or row.get('is_archived') or row.get('status') == 'Cancelled':
            continue
        if branch and canonical_branch(row.get('branch')).casefold() != branch.casefold():
            if user != 'Vijay' or not trip_data(row).get('_vijay_workbook'):
                continue
        for key in _identifiers(row, user) & entered:
            by_identifier[key].append(row)

    groups = {}
    for index, keys in enumerate(candidate_keys):
        matches = {row['request_number']: row for key in keys
                   for row in by_identifier.get(key, ())}
        if matches:
            groups[index] = sorted(matches.values(), key=lambda row: row['request_number'], reverse=True)
    return groups


def reviewed_entry_versions(groups):
    return {row['request_number']: row['updated_at'] for rows in groups.values() for row in rows}
