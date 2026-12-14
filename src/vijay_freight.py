"""Bisleri freight for Vijay, using the same dated tariffs as Killbill."""
import json
import math
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .dtr_dates import parse_dtr_date
from .vijay_locations import canonical_vijay_location


REVISION_DATE = date(2026, 9, 1)
REVISED = {3844: 4644, 4509: 5309, 5073: 5873, 6509: 7309, 8748: 9548, 10160: 10960, 4327: 5127}
DEPOTS = ("Thane", "Vasai", "Andheri", "Vidya Vihar", "Bhiwandi", "Ambernath")


def key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


@lru_cache(maxsize=1)
def freight_master():
    # Updated freight data.xlsx, Sheet2. The source is reduced to customer
    # identity, short destination and validated base charges by depot.
    path = Path(__file__).resolve().parents[1] / "data" / "vijay_freight_rates.json"
    return json.loads(path.read_text(encoding="utf-8"))


def depot(value):
    normalized = key(value)
    if any(alias in normalized for alias in ("rklogiworld", "yewai")):
        return "Bhiwandi"
    normalized = normalized.replace("ambarnath", "ambernath")
    matches = [point for point in DEPOTS if key(point) in normalized]
    return next((point for point in matches if key(point) == normalized),
                matches[0] if len(matches) == 1 else "")


def master_customer(code):
    normalized = key(code).upper()
    if re.fullmatch(r"MUMC[O0-9]+", normalized):
        normalized = normalized.replace("O", "0")
    return freight_master().get(normalized)


def saved_customers(rows):
    """Only Vijay's own completed trips contribute customer and route history."""
    customers = []
    for row in rows:
        if row.get("created_by") != "Vijay" or row.get("report_scope") == "Expense":
            continue
        if key(row.get("status")) == "cancelled":
            continue
        data = row.get("dtr_data") or {}
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                continue
        name = data.get("Customer Name") if isinstance(data, dict) else None
        if name:
            if data.get("_unloading_in_revenue"):
                # The new entry adds its own unloading charge to this base.
                # Older trips with a separately recorded charge have no flag.
                total = freight_amount(row.get("revenue"))
                unloading = freight_amount(data.get("Unloading Charges")) or 0
                if total is not None:
                    row = {**row, "revenue": round(total - unloading, 2)}
            customers.append((name, row))
    return customers


def destination_key(value):
    normalized = key(value)
    return normalized.removesuffix("maharashtra")


def revenue_freight(customer, origin, destination, trip_date, invoices, customers, code=""):
    """Resolve the customer and route, or return None for manual review."""
    name, start, end = key(customer), key(depot(origin) or origin), destination_key(destination)
    matches = [entry for entry in freight_master().values() if name and key(entry[0]) == name]
    if preferred := master_customer(code):
        if key(preferred[0]) == name:
            matches = [preferred]
    matching_routes = [entry for entry in matches if end and destination_key(entry[1]) == end]
    point = depot(origin)
    invoice_date = parse_dtr_date(trip_date)
    identifiers = str(invoices or "").split(" / ")
    if identifiers and all(re.fullmatch(r"TON[A-Z0-9/-]*\d[A-Z0-9/-]*", value, re.I) for value in identifiers):
        base = 4327
    elif matches:
        charges = {entry[2].get(point) for entry in matching_routes}
        base = charges.pop() if len(charges) == 1 else None
    else:
        if not (name and start and end and invoice_date):
            return None
        eligible = []
        for saved_name, row in customers:
            if (key(saved_name), key(depot(row.get("from_location")) or row.get("from_location")),
                    destination_key(row.get("to_location"))) != (name, start, end):
                continue
            saved_date = parse_dtr_date(row.get("trip_date"))
            rate = freight_amount(row.get("revenue"))
            if saved_date and saved_date <= invoice_date and rate:
                eligible.append((saved_date, str(row.get("created_at") or ""), rate))
        return max(eligible)[2] if eligible else None
    if base in REVISED:
        return None if invoice_date is None else float(REVISED[base] if invoice_date >= REVISION_DATE else base)
    return float(base) if base is not None else None


def freight_amount(value):
    """Convert legacy draft labels and numeric values into safe widget values."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().removeprefix("₹").strip().replace(",", "")
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def apply_revenue_suggestion(state, prefix, rate):
    """Refresh an automatic value when trip details change, preserving edits."""
    field = f"{prefix}_revenue"
    previous = f"{prefix}_revenue_suggestion"
    current = freight_amount(state.get(field))
    suggested = freight_amount(rate)
    if current is None or current == freight_amount(state.get(previous)):
        current = suggested
    # Streamlit validates the value against min_value before rendering. Draft
    # recovery can supply an old dropdown label in this same rerun.
    state[field] = current
    state[previous] = suggested


def normalize_origin(value):
    return depot(value) or canonical_vijay_location(value, origin=True)
