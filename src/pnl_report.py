from io import BytesIO
import json
import math
from decimal import Decimal, ROUND_HALF_UP
from collections import Counter, defaultdict

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .vehicle_normalization import canonical_vehicle_number
from .branch_names import canonical_branch


DIRECT_EXPENSE_COLUMNS = [
    "Route expense", "Bill discounting", "Salary", "Driver's salary", "Rent",
    "Office & General expenses", "Conveyance", "EMI", "Insurance", "Vehicle Tax",
    "Repair and maintenance", "Interest", "Extra Expense", "RTO Challan & Fine", "Tyre Purchased",
]
REPORT_EXPENSE_COLUMNS = [*DIRECT_EXPENSE_COLUMNS, "Passing expense", "Debit"]
BRANCH_PNL_COLUMNS = [
    "Branch", "Revenue-Own", "Revenue OS", "Total Revenue", "Transporter Freight",
    "Extra Exp", "Passing Exp", "Debit", "Bill Discounting", "UPI", "Salary", "Rent",
    "Office Expense", "Conveyance", "EMI", "Insurance", "Vehicle Tax", "R & M", "Toll",
    "Driver's Salary", "Diesel", "Interest", "Tyre Purchased", "Expense", "Profit",
]
VEHICLE_NO_PNL_COLUMNS = ["Vehicle No.", "Branch", "Ownership", *BRANCH_PNL_COLUMNS[1:]]


def _rounded_money_rows(rows):
    """Limit calculated report values to currency precision for UI and export."""
    return [
        {
            key: round(value, 2) if isinstance(value, (int, float)) and not isinstance(value, bool) else value
            for key, value in row.items()
        }
        for row in rows
    ]


def pnl_summary(trip_rows, expense_rows):
    revenue = sum(_amount(row, "revenue") for row in trip_rows)
    transporter = sum(_amount(row, "transporter_freight") for row in trip_rows)
    branches = sorted({canonical_branch(row.get("branch")) for row in trip_rows} - {""}, key=str.casefold)
    toll = sum(_amount(row.get("dtr_data", {}), "Toll Expense") for row in trip_rows)
    diesel = sum(_amount(row, "diesel_advance") for row in trip_rows)
    other_trip_payments = _vijay_other_payments(trip_rows) + _additional_trip_costs(trip_rows)
    categories = {name: 0.0 for name in REPORT_EXPENSE_COLUMNS}
    for row in expense_rows:
        for name, value in row.get("categories", {}).items():
            if name in categories:
                categories[name] += _amount({name: value}, name)
    direct_total = sum(categories.values())
    gross = revenue - transporter
    rows = [
        {"Particular": "Branch", "Amount": ", ".join(branches) or "—"},
        {"Particular": "Revenue", "Amount": revenue},
        {"Particular": "Transporter Freight", "Amount": -transporter},
        {"Particular": "Gross Contribution", "Amount": gross},
        {"Particular": "Toll charges", "Amount": -toll},
        {"Particular": "Diesel", "Amount": -diesel},
        *({"Particular": name, "Amount": -amount} for name, amount in categories.items()),
        {"Particular": "Additional expenses", "Amount": -direct_total},
        {"Particular": "Total Direct Expenses", "Amount": -direct_total},
        {"Particular": "Net Profit / (Loss)", "Amount": gross - toll - diesel - other_trip_payments - direct_total},
    ]
    if other_trip_payments:
        rows.insert(6, {"Particular": "Other trip payments", "Amount": -other_trip_payments})
    return _rounded_money_rows(rows)


def _amount(row, field):
    if isinstance(row, str):
        try:
            row = json.loads(row)
        except (TypeError, ValueError):
            row = {}
    if not isinstance(row, dict):
        row = {}
    try:
        value = float(row.get(field) or 0)
        return value if math.isfinite(value) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _category_total(expense_rows, *names):
    return sum(
        _amount(row.get("categories", {}), name)
        for row in expense_rows
        for name in names
    )


def _additional_trip_costs(rows):
    return sum(_amount(row.get('dtr_data', {}), field)
               for row in rows for field in ('Halting Charges','Loading Charges'))


def _trip_amount(row, field, dtr_field):
    stored = _amount(row, field)
    return stored if stored else _amount(row.get("dtr_data", {}), dtr_field)


def _vijay_other_payments(rows):
    """Cash, RTGS and Billtee are operating expenses for Vijay's own fleet."""
    return sum(
        _amount(row, "cash_advance")
        + _amount(row, "rtgs_advance")
        + _amount(row.get("dtr_data", {}), "Billtee")
        for row in rows
        if str(row.get("created_by") or "").strip() == "Vijay"
    )


def _meaningful_trip(row):
    """Exclude incomplete vehicle placeholders that cannot affect a P&L."""
    fields = (
        "revenue", "transporter_freight", "rtgs_advance", "cash_advance",
        "upi", "diesel_advance", "total_advance", "amount",
    )
    return any(abs(_amount(row, field)) > 1e-9 for field in fields)


def _meaningful_expense(row):
    return abs(_amount(row, "amount")) > 1e-9 or any(
        abs(_amount(row.get("categories", {}), category)) > 1e-9
        for category in REPORT_EXPENSE_COLUMNS
    )


def _canonical_ownership(row):
    value = str(row.get("ownership_type") or "").strip().casefold()
    if value.startswith("own"):
        return "Own"
    if value.startswith("outside"):
        return "Outside"
    if _amount(row, "transporter_freight") > 0:
        return "Outside"
    if any(abs(_amount(row, field)) > 1e-9 for field in (
        "revenue", "rtgs_advance", "cash_advance", "upi", "diesel_advance", "total_advance",
    )):
        return "Own"
    return ""


def _dominant(values, fallback="Not specified"):
    cleaned = [str(value or "").strip() for value in values if str(value or "").strip()]
    return Counter(cleaned).most_common(1)[0][0] if cleaned else fallback


def branch_pnl_summary(trip_rows, expense_rows, distribute_interest=True):
    """Build the horizontal, branch-wise P&L used by the Both report."""
    vehicle_branches = defaultdict(Counter)
    for row in trip_rows:
        vehicle = canonical_vehicle_number(row.get("vehicle_number"))
        branch = canonical_branch(row.get("branch"))
        if vehicle and branch:
            vehicle_branches[vehicle][branch] += 1

    expenses_by_branch = defaultdict(list)
    for row in expense_rows:
        branch = canonical_branch(row.get("branch"))
        if not branch:
            vehicle = canonical_vehicle_number(row.get("vehicle_number"))
            if vehicle_branches.get(vehicle):
                branch = vehicle_branches[vehicle].most_common(1)[0][0]
        expenses_by_branch[branch or "Not specified"].append(row)

    trips_by_branch = defaultdict(list)
    for row in trip_rows:
        branch = canonical_branch(row.get("branch")) or "Not specified"
        trips_by_branch[branch].append(row)
    branches = sorted(set(trips_by_branch) | set(expenses_by_branch), key=str.casefold)
    interest_shares = None
    if distribute_interest:
        interest = sum((Decimal(str(_amount(row.get("categories", {}), "Interest")))
                        for row in expense_rows), Decimal("0"))
        if interest:
            allocation_branches = ("Andheri", "Pune", "Vadodara", "Wada")
            # Allocate in paise so rounded branch figures always equal the total.
            paise = int((interest * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            share, remainder = divmod(paise, len(allocation_branches))
            interest_shares = {
                branch: (share + (index < remainder)) / 100
                for index, branch in enumerate(allocation_branches)
            }
            branches = sorted(set(branches) | set(allocation_branches), key=str.casefold)

    rows = []
    for branch in branches:
        trips = trips_by_branch[branch]
        direct = expenses_by_branch[branch]
        own = [row for row in trips if str(row.get("ownership_type") or "").strip().lower().startswith("own")]
        outside = [row for row in trips if str(row.get("ownership_type") or "").strip().lower().startswith("outside")]
        categories = {name: _category_total(direct, name) for name in REPORT_EXPENSE_COLUMNS}
        revenue_own = sum(_amount(row, "revenue") for row in own)
        revenue_outside = sum(_amount(row, "revenue") for row in outside)
        transporter = sum(_amount(row, "transporter_freight") for row in outside)
        upi = sum(_trip_amount(row, "upi", "UPI") for row in own)
        diesel = sum(_trip_amount(row, "diesel_advance", "Diesel Adv.") for row in own)
        toll = sum(_amount(row.get("dtr_data", {}), "Toll Expense") for row in own)
        repairs = categories["Repair and maintenance"] + sum(
            _amount(row.get("dtr_data", {}), "Repairs & Maintenance") for row in own
        )
        vijay_other = _vijay_other_payments(own)
        row = {
            "Branch": branch,
            "Revenue-Own": revenue_own,
            "Revenue OS": revenue_outside,
            "Total Revenue": revenue_own + revenue_outside,
            "Transporter Freight": transporter,
            "Extra Exp": categories["Route expense"] + categories["Extra Expense"] + categories["RTO Challan & Fine"] + vijay_other + _additional_trip_costs(trips),
            "Passing Exp": categories["Passing expense"],
            "Debit": categories["Debit"],
            "Bill Discounting": categories["Bill discounting"],
            "UPI": upi,
            "Salary": categories["Salary"],
            "Rent": categories["Rent"],
            "Office Expense": categories["Office & General expenses"],
            "Conveyance": categories["Conveyance"],
            "EMI": categories["EMI"],
            "Insurance": categories["Insurance"],
            "Vehicle Tax": categories["Vehicle Tax"],
            "R & M": repairs,
            "Toll": toll,
            "Driver's Salary": categories["Driver's salary"],
            "Diesel": diesel,
            "Interest": interest_shares.get(branch, 0.0) if interest_shares is not None else categories["Interest"],
            "Tyre Purchased": categories["Tyre Purchased"],
        }
        row = _rounded_money_rows([row])[0]
        row["Total Revenue"] = round(row["Revenue-Own"] + row["Revenue OS"], 2)
        row["Expense"] = round(math.fsum(row[column] for column in BRANCH_PNL_COLUMNS[4:-2]), 2)
        row["Profit"] = round(row["Total Revenue"] - row["Expense"], 2)
        rows.append(row)

    total = {"Branch": "Total"}
    for column in BRANCH_PNL_COLUMNS[1:]:
        total[column] = sum(row[column] for row in rows)
    return _rounded_money_rows([*rows, total]) if rows else []


def vehicle_pnl_summary(trip_rows, expense_rows, ownership):
    """Return the compact operations P&L requested for own/outside vehicles."""
    ownership = str(ownership or "Both")
    own_trips = [row for row in trip_rows if str(row.get("ownership_type") or "").strip().lower().startswith("own")]
    outside_trips = [row for row in trip_rows if str(row.get("ownership_type") or "").strip().lower().startswith("outside")]
    own_vehicles = {canonical_vehicle_number(row.get("vehicle_number")) for row in own_trips} - {""}
    outside_vehicles = {canonical_vehicle_number(row.get("vehicle_number")) for row in outside_trips} - {""}
    if own_trips and outside_trips:
        own_expenses = [row for row in expense_rows if canonical_vehicle_number(row.get("vehicle_number")) in own_vehicles]
        outside_expenses = [row for row in expense_rows if canonical_vehicle_number(row.get("vehicle_number")) in outside_vehicles]
    else:
        own_expenses = outside_expenses = expense_rows

    def own_rows():
        revenue = sum(_amount(row, "revenue") for row in own_trips)
        route = sum(_trip_amount(row, "upi", "UPI") for row in own_trips)
        toll = sum(_amount(row.get("dtr_data", {}), "Toll Expense") for row in own_trips)
        diesel = sum(_trip_amount(row, "diesel_advance", "Diesel Adv.") for row in own_trips)
        driver_salary = _category_total(own_expenses, "Driver's salary")
        emi = _category_total(own_expenses, "EMI")
        insurance = _category_total(own_expenses, "Insurance")
        vehicle_tax = _category_total(own_expenses, "Vehicle Tax")
        repairs = sum(_amount(row.get("dtr_data", {}), "Repairs & Maintenance") for row in own_trips)
        repairs += _category_total(own_expenses, "Repair and maintenance")
        rto_challan = _category_total(own_expenses, "RTO Challan & Fine")
        debit = _category_total(own_expenses, "Debit")
        other_trip_payments = _vijay_other_payments(own_trips)
        additional_trip_costs = _additional_trip_costs(own_trips)
        tyres = _category_total(own_expenses, "Tyre Purchased")
        expenses = route + toll + diesel + other_trip_payments + driver_salary + emi + insurance + vehicle_tax + repairs + rto_challan + debit + additional_trip_costs + tyres
        rows = [
            {"Particular": "Revenue freight", "Amount": revenue},
            {"Particular": "Route expenses (UPI)", "Amount": -route},
            {"Particular": "Toll charges", "Amount": -toll},
            {"Particular": "Diesel amount", "Amount": -diesel},
            {"Particular": "Driver's salary", "Amount": -driver_salary},
            {"Particular": "EMI", "Amount": -emi},
            {"Particular": "Insurance", "Amount": -insurance},
            {"Particular": "Vehicle Tax", "Amount": -vehicle_tax},
            {"Particular": "Repair and maintenance", "Amount": -repairs},
            {"Particular": "RTO Challan & Fine", "Amount": -rto_challan},
            {"Particular": "Debit", "Amount": -debit},
            {"Particular": "Net Profit / (Loss)", "Amount": revenue - expenses},
        ]
        if other_trip_payments:
            rows.insert(4, {"Particular": "Other trip payments", "Amount": -other_trip_payments})
        if tyres:
            rows.insert(4, {"Particular": "Tyre Purchased", "Amount": -tyres})
        if additional_trip_costs:
            rows.insert(4, {'Particular':'Halting and loading charges', 'Amount':-additional_trip_costs})
        return rows

    def outside_rows():
        revenue = sum(_amount(row, "revenue") for row in outside_trips)
        transporter = sum(_amount(row, "transporter_freight") for row in outside_trips)
        debit = _category_total(outside_expenses, "Debit")
        direct_total = sum(_amount(row, "amount") for row in outside_expenses)
        additional = direct_total - debit + _additional_trip_costs(outside_trips)
        return [
            {"Particular": "Revenue", "Amount": revenue},
            {"Particular": "Transporter Freight", "Amount": -transporter},
            {"Particular": "Additional expenses", "Amount": -additional},
            {"Particular": "Debit", "Amount": -debit},
            {"Particular": "Net Profit / (Loss)", "Amount": revenue - transporter - direct_total - _additional_trip_costs(outside_trips)},
        ]

    own = own_rows()
    outside = outside_rows()
    if ownership == "Own":
        return _rounded_money_rows(own)
    if ownership == "Outside":
        return _rounded_money_rows(outside)
    return pnl_summary(trip_rows, expense_rows)


def branch_vehicle_pnl_summary(trip_rows, expense_rows, ownership):
    """Transpose the existing Own/Outside P&L fields into branch-wise rows."""
    ownership = str(ownership or "Both").strip().title()
    if ownership not in {"Own", "Outside"}:
        return branch_pnl_summary(trip_rows, expense_rows)
    selected = [
        row for row in trip_rows
        if str(row.get("ownership_type") or "").strip().lower().startswith(ownership.lower())
    ]
    trips_by_branch = defaultdict(list)
    vehicle_branch = {}
    for row in selected:
        branch = canonical_branch(row.get("branch")) or "Not specified"
        trips_by_branch[branch].append(row)
        vehicle = canonical_vehicle_number(row.get("vehicle_number"))
        if vehicle:
            vehicle_branch[vehicle] = branch
    expenses_by_branch = defaultdict(list)
    for row in expense_rows:
        expense_ownership = str(row.get("ownership_type") or "").strip().lower()
        if expense_ownership and not expense_ownership.startswith(ownership.lower()):
            continue
        vehicle = canonical_vehicle_number(row.get("vehicle_number"))
        branch = canonical_branch(row.get("branch")) or vehicle_branch.get(vehicle)
        if branch:
            expenses_by_branch[branch].append(row)
    rows = []
    for branch in sorted(set(trips_by_branch) | set(expenses_by_branch), key=str.casefold):
        vertical = vehicle_pnl_summary(trips_by_branch[branch], expenses_by_branch[branch], ownership)
        rows.append({"Branch": branch, **{item["Particular"]: item["Amount"] for item in vertical}})
    if rows:
        total = {"Branch": "Total"}
        for column in rows[0]:
            if column != "Branch":
                total[column] = sum(float(row.get(column) or 0) for row in rows)
        rows.append(total)
    return _rounded_money_rows(rows)


def vehicle_number_pnl_summary(trip_rows, expense_rows):
    """Build one clean, deterministic P&L row per meaningful vehicle."""
    trips_by_vehicle = defaultdict(list)
    for row in trip_rows:
        if not _meaningful_trip(row):
            continue
        vehicle = canonical_vehicle_number(row.get("vehicle_number")) or "Not specified"
        trips_by_vehicle[vehicle].append(row)

    expenses_by_vehicle = defaultdict(list)
    for row in expense_rows:
        if not _meaningful_expense(row):
            continue
        vehicle = canonical_vehicle_number(row.get("vehicle_number")) or "Not specified"
        expenses_by_vehicle[vehicle].append(row)

    rows = []
    for vehicle in sorted(set(trips_by_vehicle) | set(expenses_by_vehicle), key=str.casefold):
        vehicle_trips = trips_by_vehicle[vehicle]
        vehicle_expenses = expenses_by_vehicle[vehicle]
        trip_ownerships = [_canonical_ownership(row) for row in vehicle_trips if _canonical_ownership(row)]
        expense_ownerships = [_canonical_ownership(row) for row in vehicle_expenses if _canonical_ownership(row)]
        ownership = _dominant(trip_ownerships or expense_ownerships)
        trip_branches = [canonical_branch(row.get("branch")) for row in vehicle_trips if canonical_branch(row.get("branch"))]
        expense_branches = [canonical_branch(row.get("branch")) for row in vehicle_expenses if canonical_branch(row.get("branch"))]
        branch = _dominant(trip_branches or expense_branches)
        normalized_trips = [
            {**row, "branch": branch, "ownership_type": ownership}
            for row in vehicle_trips
        ]
        normalized_expenses = [
            {**row, "branch": branch, "ownership_type": ownership}
            for row in vehicle_expenses
        ]
        branch_rows = branch_pnl_summary(normalized_trips, normalized_expenses, distribute_interest=False)
        totals = next((row for row in reversed(branch_rows) if row.get("Branch") == "Total"), {})
        rows.append({
            "Vehicle No.": vehicle,
            "Branch": branch,
            "Ownership": ownership,
            **{column: totals.get(column, 0) for column in BRANCH_PNL_COLUMNS[1:]},
        })

    if rows:
        total = {"Vehicle No.": "Total", "Branch": "", "Ownership": ""}
        for column in BRANCH_PNL_COLUMNS[1:]:
            total[column] = sum(float(row.get(column) or 0) for row in rows)
        rows.append(total)
    return _rounded_money_rows(rows)


def export_pnl(trip_rows, expense_rows, start_date, end_date, ownership=None):
    if ownership == "Vehicle No. Wise":
        rows = vehicle_number_pnl_summary(trip_rows, expense_rows)
    elif ownership in {"Own", "Outside"}:
        rows = branch_vehicle_pnl_summary(trip_rows, expense_rows, ownership)
    else:
        rows = branch_pnl_summary(trip_rows, expense_rows)
    return export_pnl_rows(rows, start_date, end_date)


def export_pnl_rows(rows, start_date, end_date):
    frame = pd.DataFrame(rows)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="P&L", startrow=2)
        ws = writer.book["P&L"]
        ws["A1"] = f"Profit & Loss | {start_date:%d-%m-%Y} to {end_date:%d-%m-%Y}"
        ws["A1"].font = Font(size=14, bold=True, color="17324D")
        final_column = max(2, len(frame.columns))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=final_column)
        fill = PatternFill("solid", fgColor="0F766E")
        for cell in ws[3]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(1)].width = 20
        for column_index in range(2, final_column + 1):
            ws.column_dimensions[get_column_letter(column_index)].width = 18
            for row_index in range(4, ws.max_row + 1):
                ws.cell(row=row_index, column=column_index).number_format = '₹#,##,##0.00;[Red]-₹#,##,##0.00'
    return output.getvalue()
