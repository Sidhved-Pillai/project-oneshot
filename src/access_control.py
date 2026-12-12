LIMITED_RECORD_BRANCH = {"Nitish": "Pune", "Gopal": "Pune", "Manish": "Wada", "Vijay": "Andheri", "Ashok": "Vadodara"}
PRIVATE_RECORD_USERS = {"Manish", "Vijay"}
FULL_DELETE_USERS = {"Sid", "Ajit", "Shyam"}
SELF_DELETE_USERS = {"Ashok", "Manish", "Nikhat", "Nitish", "Vijay"}
HIDDEN_LEADERBOARD_USERS = {"Ashok"}
OWN_REPORT_USERS = {"Ashok"}


def can_view_trip_leaderboard(user_name):
    return str(user_name or "").strip() not in HIDDEN_LEADERBOARD_USERS


def scope_report_rows(user_name, records):
    """Limit self-service reporting accounts to records they created."""
    if str(user_name or "").strip() not in OWN_REPORT_USERS:
        return list(records or [])
    return [
        record for record in records or []
        if str(record.get("created_by") or "").strip() == str(user_name or "").strip()
    ]


def can_delete_record(user_name, record):
    """Full-access users may delete any record; Nitish also manages Gopal's records."""
    if user_name in FULL_DELETE_USERS:
        return True
    creator = str(record.get("created_by") or "").strip()
    if user_name == "Nitish":
        return creator in {"Nitish", "Gopal"}
    return user_name in SELF_DELETE_USERS and creator == user_name


def can_view_record(user_name, record):
    """Private Records pages show only entries created through that user's login."""
    return user_name not in PRIVATE_RECORD_USERS or str(record.get("created_by") or "").strip() == user_name
