def entry_state_prefix(generation):
    """Return a fresh Streamlit widget namespace for one trip entry."""
    return f"trip_{int(generation)}"


def expense_state_prefix(generation):
    """Return a fresh Streamlit widget namespace for one direct expense."""
    return f"expense_{int(generation)}"


def clear_entry_state(state):
    """Remove every field and upload belonging to the completed trip entry."""
    for key in list(state):
        if str(key).startswith("trip_"):
            del state[key]


def clear_expense_state(state):
    """Remove every field and upload belonging to a completed direct expense."""
    for key in list(state):
        if str(key).startswith("expense_"):
            del state[key]


def reconcile_trip_evidence(state, prefix, file_ids):
    """Restore fields owned by a removed upload while keeping user edits."""
    files_key = f"{prefix}_autofill_files"
    previous_files = state.get(files_key, ())
    state[files_key] = file_ids
    removed = bool(set(previous_files) - set(file_ids))
    if not removed:
        return False, {}

    edited = {}
    for key, (original, filled) in state.pop(f"{prefix}_autofill_fields", {}).items():
        if key not in state:
            continue
        if state[key] == filled:
            state[key] = original
        else:
            edited[key] = state[key]
    return True, edited


def trip_field_values(state, prefix):
    return {key: state[key] for key in state if key.startswith(f"{prefix}_")}


def remember_trip_autofill(state, prefix, before, filled_keys):
    """Store the displayed values so later changes can be identified as edits."""
    key = f"{prefix}_autofill_fields"
    tracked = state.get(key, {}).copy()
    for field in filled_keys:
        if field not in state:
            continue
        filled = state[field]
        # Explicitly reset an existing widget on removal, including when it
        # was first shown by the extraction and had no previous value.
        blank = "" if isinstance(filled, str) else [] if isinstance(filled, list) else None
        original = tracked[field][0] if field in tracked else before.get(field, blank)
        if filled != original:
            tracked[field] = (original, filled)
        else:
            tracked.pop(field, None)
    if tracked:
        state[key] = tracked
    else:
        state.pop(key, None)
