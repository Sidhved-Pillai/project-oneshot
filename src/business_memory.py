import json
import re
from collections import Counter, defaultdict

from .vehicle_placer import canonical_vehicle_placer
from .transporter_profiles import canonical_transporter_name


def _text(value):
    return str(value or "").strip()


def _key(value):
    return re.sub(r"[^A-Z0-9]", "", _text(value).upper())


def _json(value):
    if isinstance(value, dict):
        return value
    try:
        return json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}


def _winner(records, field):
    values = [_text(record.get(field)) for record in records if _text(record.get(field))]
    if not values:
        return "", 0
    normalized = Counter(_key(value) for value in values)
    winning_key, count = normalized.most_common(1)[0]
    return next(value for value in reversed(values) if _key(value) == winning_key), count


def build_business_memory(rows):
    """Learn deterministic associations from records explicitly saved by users."""
    vehicles, companies = defaultdict(list), defaultdict(list)
    beneficiaries, transporters = defaultdict(list), defaultdict(list)
    for row in reversed(rows):  # oldest to newest; newest spelling wins ties
        if row.get("status") not in {"Verified", "Submitted"} or row.get("report_scope") == "Expense":
            continue
        dtr, rtgs = _json(row.get("dtr_data")), _json(row.get("rtgs_data"))
        record = {
            **row,
            "vehicle_capacity": row.get("vehicle_type") or dtr.get("Vehicle Type"),
            "transporter_name": canonical_transporter_name(
                row.get("transporter_name") or dtr.get("Transporter Name"), row.get("created_by"),
            ),
            "vehicle_placed_by": canonical_vehicle_placer(dtr.get("Veh Placed by")),
            "account_number": rtgs.get("BENE_ACC_NO"),
            "ifsc": rtgs.get("BENE_IFSC"),
        }
        if _key(row.get("vehicle_number")):
            vehicles[_key(row["vehicle_number"])].append(record)
        if _key(row.get("company_name")):
            companies[_key(row["company_name"])].append(record)
        if _key(row.get("beneficiary_name")):
            beneficiaries[_key(row["beneficiary_name"])].append(record)
        if _key(record.get("transporter_name")):
            transporters[_key(record["transporter_name"])].append(record)

    def compile_group(groups, fields):
        return {
            key: {field: value for field in fields if (value := _winner(records, field))[0]}
            for key, records in groups.items()
        }

    # Banking profiles are coherent snapshots, not independent majority votes.
    # Order by save time so a newly saved beneficiary wins even for an older trip.
    transporter_profiles, transporter_beneficiaries = {}, {}
    for key, records in transporters.items():
        ordered = sorted(records, key=lambda r: (str(r.get('updated_at') or r.get('created_at') or ''), int(r.get('id') or 0)))
        fields = ('transporter_name', 'beneficiary_name', 'account_number', 'ifsc')
        support = {field: Counter(_key(r.get(field)) for r in records) for field in fields}
        associated = {}
        # Keep complete, coherent bank snapshots for each exact named payee.
        # Imports and later trips may omit payment details; blanks must not
        # erase an earlier complete profile. Never combine unrelated payees or
        # guess between conflicting complete accounts.
        complete_by_beneficiary = defaultdict(dict)
        account_matches = defaultdict(dict)
        ifsc_matches = defaultdict(dict)

        def remember_unique(mapping, lookup, pair):
            # A None entry signals competing accounts, not a missing entry.
            if lookup not in mapping:
                mapping[lookup] = pair
            elif mapping[lookup] != pair:
                mapping[lookup] = None
        for record in ordered:
            beneficiary = _text(record.get('beneficiary_name'))
            profile = {field: (_text(record.get(field)), support[field][_key(record.get(field))]) for field in fields}
            if beneficiary:
                beneficiary_key = _key(beneficiary)
                account = profile['account_number'][0]
                ifsc = profile['ifsc'][0]
                # For fallback, require matching spelling (case/space only),
                # not a broader normalized alias that might name another payee.
                exact_name = ' '.join(beneficiary.split()).casefold()
                complete = complete_by_beneficiary[exact_name]
                if account and ifsc:
                    pair = (account, ifsc.upper())
                    complete[pair] = profile
                    remember_unique(account_matches[exact_name], account, pair)
                    remember_unique(ifsc_matches[exact_name], ifsc.upper(), pair)
                else:
                    if account:
                        pair = account_matches[exact_name].get(account)
                    elif ifsc:
                        pair = ifsc_matches[exact_name].get(ifsc.upper())
                    else:
                        pair = next(iter(complete)) if len(complete) == 1 else None
                    if pair:
                        saved = complete[pair]
                        profile = {**profile, 'account_number': saved['account_number'], 'ifsc': saved['ifsc']}
                associated[beneficiary_key] = profile
            elif not profile['account_number'][0] and not profile['ifsc'][0] and len(complete_by_beneficiary) == 1 and len(associated) == 1:
                # A fully blank imported row is not a new bank instruction.
                # Restore an earlier named snapshot only when there is just
                # one named payee and one complete account in history.
                sole = next(iter(complete_by_beneficiary.values()))
                latest_named = next(iter(associated.values()))
                if len(sole) == 1 and latest_named['account_number'][0] and latest_named['ifsc'][0]:
                    profile = latest_named
            transporter_profiles[key] = profile
        transporter_beneficiaries[key] = associated
    return {
        "vehicles": compile_group(vehicles, ["vehicle_capacity", "transporter_name", "ownership_type", "vehicle_placed_by"]),
        "companies": compile_group(companies, ["branch"]),
        "beneficiaries": compile_group(beneficiaries, ["account_number", "ifsc", "transporter_name"]),
        "transporters": transporter_profiles,
        "transporter_beneficiaries": transporter_beneficiaries,
    }


def recall(memory, category, lookup):
    """Return field -> (value, supporting record count) for an exact business key."""
    return memory.get(category, {}).get(_key(lookup), {})
