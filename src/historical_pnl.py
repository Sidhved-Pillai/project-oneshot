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


def combined_branch_pnl(months, start, end, trips, expenses, live_summary):
    """Combine supplied months with entry-based results for the remaining dates."""
    rows = []
    cursor = start

    def append_live_rows(first, last):
        if first > last:
            return
        selected = [row for row in trips if first <= row["trip_date"] <= last]
        allocated = allocate_expenses_for_period(expenses, first, last)
        rows.extend(row for row in live_summary(selected, allocated) if row["Branch"] != "Total")

    for (first, last), monthly_rows in months.items():
        append_live_rows(cursor, first - dt.timedelta(days=1))
        rows.extend(monthly_rows)
        cursor = last + dt.timedelta(days=1)
    append_live_rows(cursor, end)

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
    return [
        {"Branch": branch, **{column: float(amounts[column]) if column in amounts else "" for column in columns}}
        for branch, amounts in [*by_branch.items(), ("Total", totals)]
    ]
