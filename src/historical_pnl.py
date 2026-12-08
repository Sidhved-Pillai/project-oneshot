"""Private monthly branch totals for the combined P&L report."""

import calendar
import datetime as dt
import json
from collections import defaultdict
from decimal import Decimal

from .expense_periods import allocate_expenses_for_period


HISTORICAL_COLUMNS = (
    "Branch", "Revenue-Own", "Revenue OS", "Total Revenue", "Transporter Freight",
    "Extra Exp", "RTO Fine", "Bill Discounting", "UPI", "Salary", "Rent",
    "Office Expense", "Conveyance", "EMI", "Insurance / Tax", "R & M", "Toll",
    "Driver's Salary", "Diesel", "Interest", "Expense", "Profit",
)

NOVEMBER_2026 = (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
NOVEMBER_ANDHERI_TOTALS = {
    "Branch": "Andheri", "Total Revenue": 4_000_000, "Expense": 3_713_668,
}


def includes_november_andheri_totals(start, end):
    return start <= NOVEMBER_2026[0] and NOVEMBER_2026[1] <= end


def historical_months(configured, start, end):
    """Use monthly totals only when their entire month falls inside the selection."""
    if not configured:
        return {}
    months = {}
    for month, values in sorted(json.loads(configured).items()):
        first = dt.date.fromisoformat(f"{month}-01")
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        if start <= first and last <= end:
            months[first, last] = [dict(zip(HISTORICAL_COLUMNS, row, strict=True)) for row in values]
    return months


def combined_branch_pnl(months, start, end, trips, expenses, live_summary, *, provisional_andheri=False):
    """Combine supplied months with entry-based results for the remaining dates."""
    rows = []
    cursor = start

    def live_rows(first, last):
        if first > last:
            return []
        selected = [row for row in trips if first <= row["trip_date"] <= last]
        allocated = allocate_expenses_for_period(expenses, first, last)
        return [row for row in live_summary(selected, allocated) if row["Branch"] != "Total"]

    periods = months.keys() | {NOVEMBER_2026} if provisional_andheri else months.keys()
    for first, last in sorted(periods):
        rows.extend(live_rows(cursor, first - dt.timedelta(days=1)))
        monthly_rows = months.get((first, last))
        if monthly_rows is None:
            monthly_rows = live_rows(first, last)
        if provisional_andheri and (first, last) == NOVEMBER_2026:
            monthly_rows = [
                row for row in monthly_rows if row["Branch"] != NOVEMBER_ANDHERI_TOTALS["Branch"]
            ] + [NOVEMBER_ANDHERI_TOTALS]
        rows.extend(monthly_rows)
        cursor = last + dt.timedelta(days=1)
    rows.extend(live_rows(cursor, end))

    # Keep combined workbook categories intact when live data itemizes them differently.
    columns = list(dict.fromkeys(key for row in rows for key in row if key not in {"Branch", "Expense", "Profit"}))
    columns.extend(("Expense", "Profit"))
    by_branch = defaultdict(dict)
    for row in rows:
        amounts = by_branch[row["Branch"]]
        for column in columns:
            value = row.get(column)
            if value is not None:
                amounts[column] = amounts.get(column, Decimal(0)) + Decimal(str(value))

    totals = {column: sum((amounts.get(column, Decimal(0)) for amounts in by_branch.values()))
              for column in columns}
    if provisional_andheri:
        by_branch[NOVEMBER_ANDHERI_TOTALS["Branch"]].pop("Profit", None)
        totals.pop("Profit")
    return [
        {"Branch": branch, **{column: float(amounts[column]) if column in amounts else "" for column in columns}}
        for branch, amounts in [*by_branch.items(), ("Total", totals)]
    ]
