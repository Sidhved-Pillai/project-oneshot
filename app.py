import datetime as dt
from contextlib import nullcontext
from html import escape
from src.sid_entry_design_v5 import render_sid_styles, render_sid_header, section_heading, PATHS
from src.ajit_payment_design import render_ajit_payment_styles
from src.ajit_navigation import render_ajit_navigation_styles
from src.mobile_resume import render_mobile_resume_styles
from src.entry_drafts import entry_draft_bridge
from src.cloud_chrome import hide_manage_app
from src.web_install import route_to_install_page
import base64
import hashlib
import hmac
import json
import os
import re
from numbers import Number

import pandas as pd
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
import streamlit.components.v1 as components
from dotenv import load_dotenv
from sqlalchemy.exc import SQLAlchemyError

from src.access_control import PRIVATE_RECORD_USERS, FULL_DELETE_USERS, SELF_DELETE_USERS, can_delete_record, can_view_record, can_view_trip_leaderboard
from src.ai_intake_v8 import extract_intake, merge_same_trip_intake_rows, should_autofill_field
from src.case_jar import bisleri_invoice_candidates, bisleri_invoice_quantities, case_jar_totals, is_bisleri_invoice
from src.invoice_recovery_v4 import PRIORITY_FIELDS, scan_context, recover_entry_fields
from src.pending_payments_v23 import render_pending_payments
from src.database_recovery_store_v3 import RequestStore, database_url
from src.app_database_v2 import app_database_engine, app_database_url, load_database_snapshot, log_database_startup_failure
from src.trip_notes_v2 import render_trip_note_control, trip_note_styles
from src.business_memory_v4 import build_business_memory, recall
from src.config import ROOT
from src.row_cache_digest import row_cache_digest
from src.entry_finance import advance_summary, diesel_expense
from src.entry_state import (
    clear_entry_state, clear_expense_state, entry_state_prefix, expense_state_prefix,
    reconcile_trip_evidence, remember_trip_autofill, trip_field_values,
)
from src.expense_linking import link_expenses_to_trips
from src.invoice_numbers_v5 import combined_invoice_number, normalized_invoice_numbers, invoice_identifier_tokens
from src.invoice_display import dtr_invoice_text
from src.number_format import format_inr, indian_number
from src.expense_periods import PERIOD_EXPENSE_CATEGORIES, allocate_expenses_for_period, expense_periods, normalize_period, serialize_period
from src.current_leaderboard import branch_trip_leaderboard
from src import current_pnl_report_v10 as pnl_reporting
from src.record_filters_v3 import DIRECT_EXPENSES, RECORD_TYPES, TRIP_RECORDS, direct_expense_headings, filter_direct_expenses, filter_record_type, filter_without_invoice_evidence, sort_records_by_date
from src.records_export import export_records_excel
from src.route_expense_export import direct_expense_download_records
from src.record_integrity import can_edit_record, expense_summary
from src.record_lookup import outside_date_identifier_matches
from src.entry_date_confirmation import entry_date_requires_confirmation
from src.trip_dtr_report_v5 import DTR_REVIEW_COLUMNS, SHYAM_REMARKS, edited_dtr_frame, export_operational_dtr
from src.rtgs_report_v3 import RTGS_REVIEW_COLUMNS, export_rtgs, normalize_rtgs_records
from src.text_normalization_v3 import canonical_company, canonical_location, canonical_ownership, canonical_vehicle_capacity, plain_remark
from src.transporter_profiles import VIJAY_FREIGHT_RATES, VIJAY_TRANSPORTER_PROFILES, canonical_transporter_name, resolve_vijay_vehicle_number, vijay_transporter_for_vehicle, vijay_transporter_freight, vijay_transporter_profile
from src.vijay_locations import canonical_vijay_location
from src.vijay_freight import (DEPOTS, apply_revenue_suggestion, freight_amount, freight_master, master_customer, normalize_origin,
                              revenue_freight, saved_customers)
from src.ton_invoice import BISLERI_COMPANY, contains_ton_invoice
from src.invoice_numbers import verified_bisleri_invoice_numbers, vijay_invoice_numbers
from src.vehicle_normalization import canonical_vehicle_number
from src.vehicle_placer import CANONICAL_VEHICLE_PLACERS, LOGIN_VEHICLE_PLACERS, canonical_vehicle_placer
from src.company_brands import saint_gobain_brand
from src.company_catalog_v2 import COMPANIES, ADD_NEW, NEEDS_COMPANY_REVIEW, COMPANY_REVIEW_USERS, company_choices, is_saint_gobain_name, is_unresolved_saint_gobain, is_unapproved_company
from src.current_pnl_report_v10 import DIRECT_EXPENSE_COLUMNS
from src.current_pnl_report_v10 import combined_branch_pnl, historical_months
from src.pnl_excel import export_pnl_rows
from src.historical_dtr_batch import is_historical_dtr_import
from src.payment_access_v2 import PENDING_PAYMENT_USERS
from src.sid_dashboard import switch_to_reports
from src.pnl_dashboard_v4 import render_pnl_dashboard as render_dashboard
from src.dashboard_duplicate_review_v3 import review_duplicates
from src.audit_ui import render_logs
from src.diesel_inputs import update_diesel
from src.expense_date import seed_expense_date, remember_expense_date
from src.expense_review import apply_evidence_date, mark_expense_date_manual
from src.report_filters_v6 import render_report_filters
from src.report_status import persist_status_edits
from src.rtgs_preview import preview_rtgs_report
from src.report_filters import filter_report_rows
from src.report_grid_v2 import report_editor
from src.report_design import report_styles, report_heading, rtgs_summary, pnl_table, rtgs_search_options
from src.billtee_payments import billtee_rtgs_rows
from src.invoice_viewer import invoice_viewer_html
from src.vijay_lr_matching import attachment_key as lr_attachment_key
from src.expense_duplicates import expense_duplicate_signature
from src.expense_autofill import expense_identity_inputs
from src.upi_payments import can_send_upi, upi_rtgs_rows
from src.balance_reconciliation import reconciliation_row
from src.balance_payments import BALANCE_PAYMENT_USERS, BALANCE_PREFIX, balance_rtgs_rows, can_send_balance
from src.report_scroll import latest_rows_scroll_script
from src.dtr_review import render_dtr_review
from src.dtr_dates import parse_dtr_date, dtr_editor_key
from src.ashok_dates import parse_month_date
from src.member_sessions_v2 import signing_key, restore_member_session
from src.member_session_store import get_member_session_store
from src.member_session_ui_v2 import TOKEN_KEY, end_member_session, install_member_session_guard, session_database_unavailable
from src.branch_names import canonical_branch as normalized_branch_name
from src.batched_records_v13 import render_filters, filter_identifiers
from src.operational_dates_v2 import OPERATIONS_START
from src.access_control_v2 import LIMITED_RECORD_BRANCH
from src.entry_duplicate_ui_v2 import REVIEW_KEY, review_entry_duplicates
from src.entry_duplicates import EntryDuplicateReview, matching_entry_groups
from src.vijay_invoice_batch import DOCUMENT_ID as VIJAY_DOCUMENT_ID, source_document_id
from src.vijay_invoice_entry import render_invoice_entry
from src.vijay_additional_payment import render_additional_payment
from src.killbill_link import DOCUMENT, LINK_REASON, needs_attention, lazy_evidence
from src.invoice_archive import ArchiveError
from src.vijay_finance_v2 import project_vijay_records, vijay_finance_summary, reconcile_vijay_identifiers, reportable_rtgs_advance
from src.records_filter_url import encode_filters
from src.records_refresh import replace_saved_record
from src.tab_persistence_v4 import tab_persistence_script
from src.action_button_feedback import action_button_feedback_script
from src.record_form_v6 import record_form
from src.dialog_browser_v4 import explicit_close_script, saved_record_script, close_edited_record_script

load_dotenv(ROOT / ".env")
APP_LOGO = ROOT / 'assets' / 'logo-icon.png'
st.set_page_config(page_title="Oneshot", page_icon=str(APP_LOGO), layout="wide")
st.markdown(
    '<style>[data-testid="stToolbar"], [data-testid="stAppToolbar"], '
    '[data-testid="stDecoration"], #MainMenu {display:none !important;}</style>',
    unsafe_allow_html=True,
)
hide_manage_app()
route_to_install_page()
STORE_INTERFACE_VERSION = 54
PAYMENT_FIELDS = {"UPI": "upi", "Diesel": "diesel_advance", "Cash": "cash_advance", "RTGS": "rtgs_advance"}
STANDARD_DIRECT_EXPENSE_COLUMNS = [name for name in DIRECT_EXPENSE_COLUMNS if name != "Route expense"]
NIKHAT_DIRECT_EXPENSE_COLUMNS = [*STANDARD_DIRECT_EXPENSE_COLUMNS, "Debit"]
MANISH_DIRECT_EXPENSE_COLUMNS = [
    "Driver's salary", "Office & General expenses", "EMI", "Conveyance",
    "Insurance", "Vehicle Tax", "Repair and maintenance", "Passing expense", "Extra Expense", "RTO Challan & Fine", "Tyre Purchased",
    "Unloading charges",
]
ALL_DIRECT_EXPENSE_COLUMNS = [*DIRECT_EXPENSE_COLUMNS, "Passing expense", "Debit"]
BRANCHES = ["Wada", "Pune", "Andheri", "Vadodara"]
SPECIAL_CODE_SALT = bytes.fromhex("28d7f0e0dfb9b32fecf4f4656d309042")
SPECIAL_CODE_HASH = bytes.fromhex("b17d745a7cfdb8fad453e479e3950b905f0505478fe8268461ae74fdbc2248fb")
MEMBER_CODE_HASHES = {
    "Ajit": "a25be184e5abecae4f87eef475fbecf9b2b51c9dc3e11a9022a0196798b1e88f",
    "Nikhat": "e94e52a5680d444dafa229a26b9f7abb3f8672074febc3926c8449b11884d0f3",
    "Nitish": "ea565453a2706b0e72df78364c854e9aaaf62848ef6b292efe341dea3b207177",
    "Ashok": "2b73de44e822163f12e6c1fb0f9980a53e029cebae95329532aa38cf7d820970",
    "Gopal": "8422d601483b1cda8d20f11b17b482c756fb005912c2ac6f83baca98d6554e5c",
    "Shyam": "df10a83f647483be2a95b995e4cb9156ae713cc1765f384b9a52555d0981b541",
    "Nikhil": "40ed3b8fb38df58e9bef001c1bab0d0c9b08a4b13a84a9e7a9b4d549bb2c5e90",
    "Vinod": "48b3093ec26141bd7b8b150a7669023586f1bd3b53fd6a3a05777aa9e3d76aac",
    "Manish": "a021c3c411a4a3cb971eeb978f3df49f172c31d58a270a7d8c7a4218a2eb24f9",
    "Vijay": "d2c8a6da1a9291485a92dd8554cf42be1e28090b517a503b9d3e2fbfbc8469cb",
}
SPECIAL_MEMBERS = {"Sid", "Ajit", "Vinod", "Nikhil", "Shyam", "Nikhat"}
EXPENSE_RECORD_SUMMARY_USERS = {"Nikhat", "Shyam", "Sid", "Vinod", "Nikhil", "Ajit"}
PNL_MEMBERS = {"Sid", "Ajit", "Vinod", "Nikhil"}
AUDITED_MEMBERS = {"Ajit", "Nikhat", "Shyam"}
ASCII_BOLD = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
    "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵",
)


def canonical_branch(value):
    return normalized_branch_name(value)


def secret(name):
    if os.getenv(name):
        return os.environ[name]
    try:
        return st.secrets.get(name)
    except (FileNotFoundError, KeyError):
        return None


@st.cache_resource
def get_store(url, interface_version):
    result = RequestStore(url, engine=app_database_engine(app_database_url(url or database_url())))
    result.legacy_year_repair = result.repair_legacy_years()
    result.saint_gobain_group_repair = result.repair_saint_gobain_groups()
    return result


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={list: row_cache_digest})
def cached_business_memory(rows, profile_revision=4):
    return build_business_memory(rows)  # Rebuild cached suggestions using the transporter masters.


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={list: row_cache_digest})
def cached_records_excel(rows):
    # Revision 3: include trip-linked route costs in the Route expense column.
    return export_records_excel(rows)


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={list: row_cache_digest})
def cached_expenses_excel(rows):
    # Revision 3: combine saved direct expenses with filtered trip route costs.
    return export_records_excel(rows, direct_expenses=True)


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={pd.DataFrame: row_cache_digest})
def cached_dtr_excel(frame):
    # Layout revision 4: include Shyam’s report remarks when present.
    return export_operational_dtr(frame)


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={list: row_cache_digest})
def cached_report_dtr_frame(ordered_trips, known_companies, known_locations):
    records = []
    for i, row in enumerate(ordered_trips, 1):
        data = dict(unpack(row.get("dtr_data")))
        # Scalar record fields are the authoritative values used by Records.
        for column, field in {
            "Date": "trip_date", "Branch": "branch", "Vehicle No.": "vehicle_number",
            "Revenue": "revenue", "Transporter Freight": "transporter_freight",
            "RTGS ADVANCE": "rtgs_advance", "Cash Adv.": "cash_advance", "UPI": "upi",
            "Diesel Adv.": "diesel_advance", "Total Adv.": "total_advance",
            "Balance Amt.": "balance_amount", "Payment": "payment",
            "Invoice No.": "invoice_number",
        }.items():
            if row.get(field) is not None:
                data[column] = row[field]
        data["Compnay Name"] = canonical_company(data.get("Compnay Name") or row.get("company_name"), known_companies)
        data["Vehicle No."] = canonical_vehicle_number(data.get("Vehicle No.") or row.get("vehicle_number"))
        data["Vehicle Type"] = canonical_vehicle_capacity(data.get("Vehicle Type") or row.get("vehicle_type"))
        data["Own/Outside Veh."] = canonical_ownership(data.get("Own/Outside Veh.") or row.get("ownership_type"))
        data["From"] = canonical_location(data.get("From") or row.get("from_location"), known_locations)
        data["To"] = canonical_location(data.get("To") or row.get("to_location"), known_locations)
        data["Veh Placed by"] = canonical_vehicle_placer(data.get("Veh Placed by"))
        data["Transporter Name"] = canonical_transporter_name(
            data.get("Transporter Name") or row.get("transporter_name"), row.get("created_by"),
        )
        data["Toll Expense"] = data.get("Toll Expense", "")
        data["Repairs & Maintenance"] = data.get("Repairs & Maintenance", "")
        if row.get("report_scope") == "Expense":
            categories = " · ".join(f"{name} ₹{number(value):,.2f}" for name, value in data.get("categories", {}).items() if value)
            data["Compnay Name"] = data["Compnay Name"] or "Direct Expense"
            data["Benificiary Name"] = row.get("beneficiary_name", "")
            data["Remark"] = " · ".join(filter(None, ("Direct Expense", categories, row.get("notes"))))
            records.append({column: data.get(column, "") for column in DTR_REVIEW_COLUMNS} | {"Sr No.": i})
            continue
        data["Remark"] = (row.get("notes") if data.get("_vijay_workbook") else "") or trip_auto_remark(
            data.get("Vehicle No.") or row.get("vehicle_number"), data["From"], data["To"],
            data["Vehicle Type"], data.get("Date") or row.get("trip_date"),
        )
        records.append({column: data.get(column, "") for column in DTR_REVIEW_COLUMNS} | {"Sr No.": i})
    frame = pd.DataFrame(records, columns=DTR_REVIEW_COLUMNS)
    frame['Invoice No.'] = frame['Invoice No.'].map(dtr_invoice_text)
    return frame


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={pd.DataFrame: row_cache_digest})
def cached_rtgs_excel(frame, report_date):
    # Export revision 2: preserve one bank row per selected payment/trip.
    return export_rtgs(frame, report_date)


@st.cache_data(show_spinner=False, max_entries=12, hash_funcs={list: row_cache_digest})
def cached_pnl_excel(rows, start, end):
    return export_pnl_rows(rows, start, end)


def clean_text(value):
    return "" if value is None or (not isinstance(value, str) and pd.isna(value)) else str(value).strip()


def scope_report_rows(user_name, records):
    """Keep Ashok's self-service reports limited to records he created."""
    if clean_text(user_name) != "Ashok":
        return list(records or [])
    return [row for row in records or [] if clean_text(row.get("created_by")) == "Ashok"]


def number(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def dtr_cell_value(value):
    """Normalize editor values so unchanged rows are not written again."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return ""
    if isinstance(value, (dt.date, dt.datetime, pd.Timestamp)):
        return pd.Timestamp(value).date().isoformat()
    if isinstance(value, Number) and not isinstance(value, bool):
        return float(value)
    return clean_text(value)


def changed_dtr_rows(original, edited):
    edited = edited.reindex(columns=original.columns)
    return [
        index for index, (before, after) in enumerate(zip(
            original.itertuples(index=False, name=None), edited.itertuples(index=False, name=None)
        ))
        if any(dtr_cell_value(left) != dtr_cell_value(right) for left, right in zip(before, after))
    ]


def dtr_record_update_values(saved_row, edited_row):
    """Translate one edited DTR row back into its persisted record fields."""
    data = dict(edited_row)
    trip_date = (parse_month_date(data.get("Date"), saved_row.get("trip_date"))
                 if saved_row.get("created_by") == "Ashok" else parse_dtr_date(data.get("Date")))
    if trip_date is None or trip_date < OPERATIONS_START:
        raise ValueError("Enter a valid trip date. Ashok's historical edits must stay in the record's original month.")
    branch = canonical_branch(data.get("Branch"))
    company = canonical_company(data.get("Compnay Name"), KNOWN_COMPANIES)
    vehicle = canonical_vehicle_number(data.get("Vehicle No."))
    capacity = canonical_vehicle_capacity(data.get("Vehicle Type"))
    ownership = canonical_ownership(data.get("Own/Outside Veh."))
    origin = canonical_location(data.get("From"), KNOWN_LOCATIONS)
    destination = canonical_location(data.get("To"), KNOWN_LOCATIONS)
    beneficiary = clean_text(data.get("Benificiary Name"))
    transporter = canonical_transporter_name(data.get("Transporter Name"), saved_row.get("created_by"))
    remark = clean_text(data.get("Remark"))
    total_advance = number(data.get("Total Adv."))
    if clean_text(saved_row.get("created_by")) == "Ashok":
        summary = advance_summary(
            number(data.get("Transporter Freight")),
            *(number(data.get(field)) for field in ("RTGS ADVANCE", "Cash Adv.", "UPI", "Diesel Adv.", "Billtee")),
        )
        total_advance = float(summary["total_advance"])
        data["Total Adv."] = total_advance
        data["Balance Amt."] = float(summary["balance_payable"])
    dtr = {
        **unpack(saved_row.get("dtr_data")),
        **{column: data.get(column, "") for column in DTR_REVIEW_COLUMNS if column != "Sr No."},
        "Branch": branch, "Compnay Name": company, "Date": trip_date,
        "Vehicle No.": vehicle, "Vehicle Type": capacity, "Own/Outside Veh.": ownership,
        "From": origin, "To": destination, "Benificiary Name": beneficiary,
        "Transporter Name": transporter,
        "Veh Placed by": canonical_vehicle_placer(data.get("Veh Placed by")),
    }
    if clean_text(saved_row.get("created_by")) == "Ashok":
        dtr["_beneficiary_profile_version"] = 2
    rtgs = {
        **unpack(saved_row.get("rtgs_data")),
        "BNF_NAME": beneficiary, "AMOUNT": number(data.get("RTGS ADVANCE")),
        "REMARK": remark, "Origin Area": branch,
    }
    return {
        "trip_date": trip_date, "branch": branch, "company_name": company,
        "vehicle_number": vehicle, "vehicle_type": capacity, "ownership_type": ownership,
        "from_location": origin, "to_location": destination,
        "invoice_number": clean_text(data.get("Invoice No.")),
        "beneficiary_name": beneficiary, "transporter_name": transporter,
        "revenue": number(data.get("Revenue")),
        "transporter_freight": number(data.get("Transporter Freight")),
        "rtgs_advance": number(data.get("RTGS ADVANCE")),
        "cash_advance": number(data.get("Cash Adv.")), "upi": number(data.get("UPI")),
        "diesel_quantity": number(data.get("Diesel Qty")) or None,
        "diesel_advance": number(data.get("Diesel Adv.")),
        "total_advance": total_advance, "amount": total_advance,
        "balance_amount": number(data.get("Balance Amt.")),
        "payment": number(data.get("Payment")), "notes": remark,
        "dtr_data": dtr, "rtgs_data": rtgs,
    }


def spreadsheet_value(row, *names):
    """Read either the Records export headings or the older DTR headings."""
    normalized = {re.sub(r"\s+", " ", clean_text(key)).casefold(): value for key, value in row.items()}
    for name in names:
        value = normalized.get(re.sub(r"\s+", " ", name).casefold())
        if clean_text(value):
            return value
    return ""


def imported_dtr_row(row, user_name):
    """Translate one downloaded-Records/DTR spreadsheet row to the DTR model."""
    is_ashok = clean_text(user_name) == "Ashok"
    return {
        "Branch": spreadsheet_value(row, "Branch") or ("Vadodara" if is_ashok else "Andheri"),
        "Compnay Name": spreadsheet_value(row, "Company Name", "Compnay Name") or ("Saint-Gobain India Private Limited" if is_ashok else "Bisleri International Private Limited"),
        "Date": spreadsheet_value(row, "Date"),
        "Vehicle No.": spreadsheet_value(row, "Vehicle Number", "Vehicle No."),
        "Vehicle Type": spreadsheet_value(row, "Vehicle Capacity", "Vehicle Type"),
        "Own/Outside Veh.": spreadsheet_value(row, "Own / Outside", "Own/Outside Veh.", "Own/Outside Vehicle"),
        "From": spreadsheet_value(row, "From"),
        "To": spreadsheet_value(row, "To"),
        "LR No.": spreadsheet_value(row, "LR Number", "LR No."),
        "Invoice No.": spreadsheet_value(row, "Invoice Number", "Invoice No."),
        "Customer Name": spreadsheet_value(row, "Customer Name"),
        "Revenue": spreadsheet_value(row, "Revenue Freight", "Revenue"),
        "Transporter Freight": spreadsheet_value(row, "Transporter Freight"),
        "RTGS ADVANCE": spreadsheet_value(row, "RTGS", "RTGS ADVANCE"),
        "Cash Adv.": spreadsheet_value(row, "Cash", "Cash Adv."),
        "UPI": spreadsheet_value(row, "UPI"),
        "Diesel Qty": spreadsheet_value(row, "Diesel Qty"),
        "Diesel Adv.": spreadsheet_value(row, "Diesel", "Diesel Adv."),
        "Billtee": spreadsheet_value(row, "Billtee"),
        "Total Adv.": spreadsheet_value(row, "Total Advance", "Total Adv."),
        "Balance Amt.": spreadsheet_value(row, "Balance Amount", "Balance Amt."),
        "Payment": spreadsheet_value(row, "Payment"),
        "Toll Expense": spreadsheet_value(row, "Toll Expense"),
        "Repairs & Maintenance": spreadsheet_value(row, "Repairs & Maintenance"),
        "Repair Reason": spreadsheet_value(row, "Repair Reason"),
        "Diesel Pump Name": spreadsheet_value(row, "Diesel Pump Name"),
        "Benificiary Name": spreadsheet_value(row, "Beneficiary Name", "Benificiary Name"),
        "Transporter Name": spreadsheet_value(row, "Transporter Name"),
        "Veh Placed by": spreadsheet_value(row, "Vehicle Placed By", "Veh Placed by") or user_name,
        "LR Status": spreadsheet_value(row, "LR Status"),
        "Received Date": spreadsheet_value(row, "Received Date"),
        "SG & Bisleri Damages": spreadsheet_value(row, "SG & Bisleri Damages"),
        "Remark": spreadsheet_value(row, "Remarks", "Remark"),
        "Debit Amt.": spreadsheet_value(row, "Debit Amt."),
        "Review Notes": spreadsheet_value(row, "Review Notes"),
    }


def import_fingerprint(item):
    stable = {key: dtr_cell_value(value) for key, value in item.items() if key != "Sr No."}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


def import_identifier_tokens(value):
    return invoice_identifier_tokens(value)


def import_fallback_key(item):
    """Detect repeated rows even when both invoice and LR numbers are blank."""
    trip_date = parse_dtr_date(item.get("Date"))
    return (
        trip_date.isoformat() if trip_date else "",
        canonical_vehicle_number(item.get("Vehicle No.")),
        clean_text(item.get("From")).casefold(), clean_text(item.get("To")).casefold(),
        number(item.get("Revenue")),
    )


def reset_invalid_widget_choice(key, options, default):
    """Prevent dynamic selectboxes from receiving a value removed by filters."""
    if key in st.session_state and st.session_state.get(key) not in options:
        st.session_state[key] = default


def rtgs_row_styles(row):
    """Make completed RTGS rows recognizable without horizontally scrolling."""
    if clean_text(row.get("RTGS Status")) == "RTGS Done":
        style = "background-color: #dcfce7; color: #14532d"
    else:
        style = "background-color: #ffffff; color: #1f2937"
    return [style] * len(row)


def canonicalize_placer_state(key):
    st.session_state[key] = canonical_vehicle_placer(st.session_state.get(key, ""))


def apply_vijay_transporter_profile(prefix):
    if recall(business_memory, "transporters", st.session_state.get(f"{prefix}_transporter_name")):
        apply_saved_transporter_profile(prefix)
        return
    profile = vijay_transporter_profile(st.session_state.get(f"{prefix}_transporter_name"))
    for field, value in profile.items():
        if field != "transporter_name":
            st.session_state[f"{prefix}_{field}"] = value


def apply_saved_transporter_profile(prefix):
    profile = recall(
        business_memory, "transporters",
        st.session_state.get(f"{prefix}_transporter_name"),
    )
    state_fields = {
        "beneficiary_name": "beneficiary_name",
        "account_number": "beneficiary_account_number",
        "ifsc": "beneficiary_ifsc_code",
    }
    for source_field, state_field in state_fields.items():
        value = profile.get(source_field, ("", 0))[0]
        # Clear details from the previous transporter when the selected/new
        # transporter has no saved value; never carry banking data across.
        st.session_state[f"{prefix}_{state_field}"] = value


def apply_saved_beneficiary_profile(prefix):
    associated = recall(business_memory, "transporter_beneficiaries",
                        st.session_state.get(f"{prefix}_transporter_name"))
    beneficiary_key = re.sub(r"[^A-Z0-9]", "", clean_text(st.session_state.get(f"{prefix}_beneficiary_name")).upper())
    profile = associated.get(beneficiary_key, {})
    for source, target in (("account_number", "beneficiary_account_number"), ("ifsc", "beneficiary_ifsc_code")):
        st.session_state[f"{prefix}_{target}"] = profile.get(source, ("", 0))[0]


def beneficiary_selector(prefix, column, memory, transporter):
    key = f"{prefix}_beneficiary_name"
    associated = recall(memory, "transporter_beneficiaries", transporter)
    options = ["", *sorted({profile['beneficiary_name'][0] for profile in associated.values()}, key=str.casefold)]
    selected = clean_text(st.session_state.get(key))
    if selected and selected not in options:
        options.append(selected)
    return column.selectbox("Beneficiary name", options, key=key,
        index=options.index(selected) if selected in options else 0,
        accept_new_options=True, placeholder="Type or select a beneficiary",
        on_change=apply_saved_beneficiary_profile, args=(prefix,))


def transporter_selector(prefix, column, memory, user):
    key = f"{prefix}_transporter_name"
    choices = sorted({canonical_transporter_name(profile.get('transporter_name', ('', 0))[0], user)
                      for profile in memory.get('transporters', {}).values()} - {''}, key=str.casefold)
    selected = canonical_transporter_name(st.session_state.get(key), user)
    options = ['', *choices]
    if selected and selected not in options:
        options.append(selected)
    if st.session_state.get(key) != selected:
        st.session_state[key] = selected
    # The explicit current index preserves selection when a newly typed name
    # becomes an option or the saved options change between reruns.
    return column.selectbox('Transporter name', options, key=key,
        index=options.index(selected), accept_new_options=True,
        placeholder='Type or select a transporter',
        on_change=apply_saved_transporter_profile, args=(prefix,))


def apply_vijay_freight_rate(prefix):
    revenue = st.session_state.get(f"{prefix}_revenue")
    st.session_state[f"{prefix}_transporter_freight"] = vijay_transporter_freight(revenue)


def apply_vijay_vehicle_profile(prefix, update_vehicle=True):
    vehicle_key = f"{prefix}_vehicle_number"
    resolved_vehicle = resolve_vijay_vehicle_number(st.session_state.get(vehicle_key))
    transporter = vijay_transporter_for_vehicle(resolved_vehicle)
    if not transporter:
        return
    if update_vehicle:
        st.session_state[vehicle_key] = resolved_vehicle
    st.session_state[f"{prefix}_transporter_name"] = transporter
    st.session_state[f"{prefix}_ownership_type"] = "Own"
    for field, value in vijay_transporter_profile(transporter).items():
        st.session_state[f"{prefix}_{field}"] = value


def is_own_vehicle(ownership_type):
    return clean_text(ownership_type).casefold().startswith("own")


def ownership_matches(ownership_type, selected):
    if selected in (None, "", "Both"):
        return True
    return is_own_vehicle(ownership_type) if selected == "Own" else clean_text(ownership_type).casefold().startswith("outside")


def applicable_transporter_freight(ownership_type, amount):
    return 0.0 if is_own_vehicle(ownership_type) else number(amount)


def verify_special_access_code(value):
    entered = clean_text(value)
    configured = clean_text(secret("SPECIAL_ACCESS_CODE"))
    if configured:
        return hmac.compare_digest(entered, configured)
    candidate = hashlib.pbkdf2_hmac("sha256", entered.encode(), SPECIAL_CODE_SALT, 600_000)
    return hmac.compare_digest(candidate, SPECIAL_CODE_HASH)


def identify_member(value):
    if verify_special_access_code(value):
        return "Sid"
    candidate = hashlib.pbkdf2_hmac("sha256", clean_text(value).encode(), SPECIAL_CODE_SALT, 600_000)
    for member, digest in MEMBER_CODE_HASHES.items():
        if hmac.compare_digest(candidate, bytes.fromhex(digest)):
            return member
    return None


def logout():
    """End this browser session and remove its reconnect credentials."""
    st.session_state["_logout_requested"] = True


def set_authenticated_member(member, token):
    st.session_state["authenticated"] = True
    st.session_state["authenticated_user"] = member
    st.session_state["is_special_member"] = member in SPECIAL_MEMBERS
    st.session_state[TOKEN_KEY] = token
    if st.query_params.get("member_session") != token:
        st.query_params["member_session"] = token


def require_authentication():
    session_codes = {**MEMBER_CODE_HASHES, "Sid": SPECIAL_CODE_HASH.hex()}
    try:
        registry = get_member_session_store(secret("DATABASE_URL") or database_url())
        if st.session_state.get("_logout_requested"):
            end_member_session(registry=registry)
        token = st.session_state.get(TOKEN_KEY) or st.query_params.get("member_session", "")
        member = registry.restore(token, session_codes)
        if token and not token.startswith("v2."):
            # Upgrade reconnect credentials still valid on a warm deployment.
            key = signing_key(clean_text(secret("SESSION_SIGNING_KEY")))
            member = restore_member_session(token, key, session_codes)
            if member:
                token = registry.issue(member, session_codes)
        if not token and not st.query_params.get("ashok_session") and st.session_state.get("authenticated"):
            # Preserve an already authenticated Streamlit session from before reconnect credentials.
            member = st.session_state.get("authenticated_user")
            if member in session_codes:
                token = registry.issue(member, session_codes)
        if member and token:
            set_authenticated_member(member, token)
            install_member_session_guard(registry, session_codes)
            return
        if st.session_state.get("authenticated"):
            end_member_session(expired=True)
    except SQLAlchemyError as exc:
        session_database_unavailable(exc)
    if token or st.query_params.get('ashok_session'):
        # An old reconnect URL can arrive in the same rerun as a valid form
        # submission. Remove its credentials without clearing the login widgets.
        st.query_params.pop('member_session', None)
        st.query_params.pop('ashok_session', None)
        st.session_state['_session_expired'] = True
    login_panel = st.empty()
    with login_panel.container():
        if st.session_state.get('_session_expired'):
            st.info('Your session expired. Sign in again to continue.')
        st.markdown("""
    <style>
    [data-testid="stAppViewContainer"]{background:radial-gradient(circle at 50% 18%,rgba(41,151,255,.16),transparent 28rem),#f5f5f7}
    [data-testid="stHeader"]{background:transparent}.block-container{max-width:520px;padding-top:15vh}
    .login-heading{text-align:center;margin-bottom:24px}.login-heading h1{margin:0;color:#1d1d1f;font:800 2rem -apple-system,BlinkMacSystemFont,'SF Pro Display',sans-serif;letter-spacing:-.045em}
    [data-testid="stForm"]{padding:24px;border:1px solid rgba(255,255,255,.9);border-radius:24px;background:rgba(255,255,255,.72);box-shadow:0 18px 50px rgba(31,52,78,.12);backdrop-filter:blur(24px);-webkit-backdrop-filter:blur(24px)}
    [data-testid="InputInstructions"]{display:none!important}
    [data-testid="stFormSubmitButton"] button{width:100%;min-height:44px;border:0;border-radius:999px;color:#fff;background:#0071e3;font-weight:700}
    </style>
    <div class="login-heading"><h1>Oneshot</h1></div>
        """, unsafe_allow_html=True)
        with st.form("special_member_login"):
            access_code = st.text_input("Enter the member access code to continue", type="password", max_chars=6, key="special_access_code")
            submitted = st.form_submit_button("Continue", use_container_width=True)
    if submitted:
        member = identify_member(access_code) if len(access_code) in {4, 5, 6} and access_code.isdigit() else None
        if member:
            try:
                token = registry.issue(member, session_codes)
            except SQLAlchemyError as exc:
                session_database_unavailable(exc)
            set_authenticated_member(member, token)
            st.session_state["welcome_pending"] = True
            st.session_state.pop("special_access_code", None)
            st.session_state.pop('_session_expired', None)
            install_member_session_guard(registry, session_codes)
            login_panel.empty()
            return
        st.error("Incorrect access code. Please try again.")
    st.stop()


def as_date(value):
    if value is not pd.NaT:
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, dt.date):
            return value
    parsed = pd.to_datetime(value, errors="coerce")
    return parsed.date() if not pd.isna(parsed) else dt.date.today()


def unpack(value):
    if isinstance(value, dict):
        return value
    try:
        return json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}


def request_label(row_or_number, date=None):
    prefix = "Request"
    if isinstance(row_or_number, dict) and row_or_number.get("_confirmed_balance"):
        return "Confirmed Balance · " + clean_text(row_or_number.get("transporter_name"))
    if isinstance(row_or_number, dict):
        if row_or_number.get("report_scope") == "Expense":
            prefix = "Expense Request"
        date = row_or_number.get("trip_date")
        row_or_number = row_or_number.get("request_number", "")
    suffix = clean_text(row_or_number).split("-")[-1].lstrip("0") or "1"
    return f"{prefix} - {as_date(date):%d/%m/%y} · {suffix}"


def record_select_label(row):
    dtr = unpack(row.get("dtr_data"))
    placed_by = canonical_vehicle_placer(dtr.get("Veh Placed by")) or "Not specified"
    billtee = number(dtr.get("Billtee"))
    billtee_text = indian_number(billtee, 0 if billtee.is_integer() else 2)
    details = f"{placed_by}, Billtee Amt: {billtee_text}".translate(ASCII_BOLD)
    return f"{request_label(row)} [{details}]"


def duplicate_records(rows, include_originals=False):
    """Return redundant copies while retaining the oldest record in each group."""
    grouped = {}
    duplicate_sets = {}
    duplicates = []
    for row in sorted(rows, key=lambda item: int(item.get("id") or 0)):
        invoice = clean_text(row.get("invoice_number")).casefold()
        signature = (
            row.get("report_scope"), as_date(row.get("trip_date")),
            re.sub(r"[^a-z0-9]", "", clean_text(row.get("vehicle_number")).casefold()),
            invoice or clean_text(row.get("from_location")).casefold(),
            "" if invoice else clean_text(row.get("to_location")).casefold(),
            "" if invoice else round(number(row.get("revenue")), 2),
            "" if invoice else round(number(row.get("amount")), 2),
        )
        if row.get('report_scope') == 'Expense':
            signature = expense_duplicate_signature(row)
        if clean_text(row.get('created_by')) == 'Manish' and row.get('report_scope') != 'Expense':
            lr = re.sub(r'[^a-z0-9]', '', clean_text(unpack(row.get('dtr_data')).get('LR No.')).casefold())
            if not lr:
                continue  # A repeated invoice alone is never evidence of a duplicate for Manish.
            signature = ('Manish LR', lr)
        if signature in grouped:
            duplicates.append(row)
            duplicate_sets.setdefault(signature, {'original':grouped[signature], 'duplicates':[]})['duplicates'].append(row)
        else:
            grouped[signature] = row
    return list(duplicate_sets.values()) if include_originals else duplicates


def trip_auto_remark(vehicle_number, origin, destination, vehicle_capacity, trip_date):
    digits = "".join(character for character in clean_text(vehicle_number) if character.isdigit())[-4:]
    origin, destination = canonical_location(origin), canonical_location(destination)
    route = f"{origin} to {destination}" if origin and destination else origin or destination
    return plain_remark(digits, route, canonical_vehicle_capacity(vehicle_capacity), f"{as_date(trip_date):%d %m %Y}", "TA")


def expense_auto_remark(vehicle_number, beneficiary_name, categories, expense_date):
    digits = "".join(character for character in clean_text(vehicle_number) if character.isdigit())[-4:]
    category_text = " ".join(categories)
    return plain_remark(digits, clean_text(beneficiary_name), category_text, f"{as_date(expense_date):%d %m %Y}", "DE")


def sync_auto_remark(widget_key, generated):
    tracker_key = f"{widget_key}_generated"
    current = clean_text(st.session_state.get(widget_key))
    previous = clean_text(st.session_state.get(tracker_key))
    if generated and (not current or current == previous):
        st.session_state[widget_key] = generated
    st.session_state[tracker_key] = generated


def rtgs_remark(row):
    """Build the standard bank remark: vehicle, route, capacity, date, TA."""
    return trip_auto_remark(
        row.get("vehicle_number"), row.get("from_location"), row.get("to_location"),
        row.get("vehicle_type"), row.get("trip_date"),
    )


def evidence(upload, audio):
    files = []
    uploads = upload if isinstance(upload, list) else ([upload] if upload else [])
    for item in uploads:
        files.append({"filename": item.name, "mime_type": item.type or "application/octet-stream", "data": item.getvalue()})
    if audio:
        files.append({"filename": "voice-instruction.wav", "mime_type": audio.type or "audio/wav", "data": audio.getvalue()})
    return files


def sync_bisleri_invoice_fields(state, prefix, invoices):
    """Update the invoice and quantity widgets together when the evidence changes."""
    split_key = f"{prefix}_bisleri_invoices"
    previous = state.get(split_key, [])
    if previous == invoices:
        return
    for index in range(max(len(previous), len(invoices))):
        suffix = f"_{index + 1}" if index else ""
        invoice, cases, jars = invoices[index] if index < len(invoices) else ("", None, None)
        for field, value in (("invoice_number", invoice), ("cases", cases), ("jars", jars)):
            state[f"{prefix}_{field}{suffix}"] = value
    state[split_key] = invoices
    state[f"{prefix}_invoice_numbers"] = [invoice for invoice, _, _ in invoices if invoice]
    company_key = f"{prefix}_company_name"
    bisleri_company = "Bisleri International Private Limited"
    if invoices:
        state[company_key] = bisleri_company
    elif state.get(company_key) == bisleri_company:
        state.pop(company_key)


def autofill(files, instruction, prefix, mode="ENTRY"):
    if not files:
        return
    digest = hashlib.sha256()
    for item in files:
        digest.update(item["data"])
    digest.update(instruction.encode())
    signature = digest.hexdigest()
    if st.session_state.get(f"{prefix}_evidence_hash") == signature:
        return
    if st.session_state.get(f"{prefix}_failed_evidence_hash") == signature:
        st.warning('Photo/file autofill did not complete. Use Retry photo/file autofill to try again.')
        return
    if mode == "ENTRY":
        st.session_state.pop(f"{prefix}_shipment_invoice_brand", None)
        st.session_state.pop(f"{prefix}_bisleri_invoice_detected", None)
        if current_user != "Vijay":
            st.session_state.pop(f"{prefix}_evidence_hash", None)
    bisleri_invoices = []
    try:
        if mode == 'ENTRY':
            instruction = scan_context(instruction, current_user, allowed_entry_branches)
        with st.spinner("Reading the evidence and filling the form…"):
            if mode == "ENTRY" and len(files) > 1:
                individual_results = {}
                for item in files:
                    identity = hashlib.sha256(item["data"]).digest()
                    if identity in individual_results:
                        continue
                    individual = extract_intake(
                        secret("GEMINI_API_KEY"), mode, instruction, [item], secret("GEMINI_MODEL"),
                    )[0]
                    if current_user == "Vijay":
                        individual = recover_entry_fields(
                            individual, extract_intake, secret("GEMINI_API_KEY"), instruction,
                            [item], secret("GEMINI_MODEL"), allowed_entry_branches,
                            [row.get("vehicle_number") for row in normalization_rows],
                        )
                    individual_results[identity] = individual
                extracted_rows = [row for individual in individual_results.values() for row in individual.rows]
                result = next(iter(individual_results.values()))
                if current_user == "Vijay":
                    # Two scans of the same invoice must not count its products twice.
                    distinct = {}
                    for index, row in enumerate(extracted_rows):
                        ids = vijay_invoice_numbers([row.invoice_number, *row.invoice_numbers, row.lr_invoice_number])
                        identity = tuple(sorted(ids)) or index
                        if identity not in distinct or (
                            case_jar_totals(distinct[identity].items) == (None, None)
                            and case_jar_totals(row.items) != (None, None)
                        ):
                            distinct[identity] = row
                    extracted_rows = list(distinct.values())
                merged = merge_same_trip_intake_rows(extracted_rows)
                if merged and current_user != "Vijay":
                    bisleri_invoices = bisleri_invoice_quantities(extracted_rows, merged.invoice_numbers)
                if current_user == "Vijay" or bisleri_invoices:
                    result.rows = [merged] if merged else []
                else:
                    result, _ = extract_intake(secret("GEMINI_API_KEY"), mode, instruction, files, secret("GEMINI_MODEL"))
            else:
                result, _ = extract_intake(secret("GEMINI_API_KEY"), mode, instruction, files, secret("GEMINI_MODEL"))
            if mode == 'ENTRY' and (current_user != "Vijay" or len(files) == 1):
                result = recover_entry_fields(result, extract_intake, secret('GEMINI_API_KEY'), instruction,
                    files, secret('GEMINI_MODEL'), allowed_entry_branches,
                    [row.get('vehicle_number') for row in normalization_rows])
            if mode == "ENTRY" and current_user == "Manish" and result.rows and not bisleri_invoices:
                row = result.rows[0]
                if is_bisleri_invoice(row):
                    candidates = bisleri_invoice_candidates(row)
                    invoice = candidates[0] if len(candidates) == 1 else row.invoice_number
                    bisleri_invoices = [(invoice, *case_jar_totals(row.items))]
            if mode == "ENTRY" and current_user in {"Vijay", "Ajit"} and result.rows:
                row = result.rows[0]
                row.cases, row.jars = case_jar_totals(row.items)
            shipment_brand = None
            bisleri_invoice_detected = False
            if mode == "ENTRY" and result.rows and any(
                item["mime_type"].startswith("image/") or item["mime_type"] == "application/pdf"
                for item in files
            ):
                row = result.rows[0]
                if getattr(row, "is_saint_gobain_invoice", False):
                    shipment_brand = saint_gobain_brand(row.company_name)
                bisleri_invoice_detected = getattr(row, "is_bisleri_tax_invoice", False) and (
                    "bisleri" in clean_text(row.company_name).casefold()
                    or bool(verified_bisleri_invoice_numbers(
                        [row.invoice_number, *row.invoice_numbers],
                    ))
                )
            if mode == "ENTRY" and current_user == "Vijay" and result.rows:
                row = result.rows[0]
                raw_invoice_candidates = [row.invoice_number, *row.invoice_numbers]
                if not row.invoice_number and not row.invoice_numbers:
                    raw_invoice_candidates.append(row.lr_invoice_number)
                verified_invoices = vijay_invoice_numbers(raw_invoice_candidates)
                rejected = normalized_invoice_numbers(raw_invoice_candidates)
                row.invoice_numbers = verified_invoices
                row.invoice_number = verified_invoices[0] if verified_invoices else ""
                row.lr_invoice_number = ""
                if any(not vijay_invoice_numbers([value]) for value in rejected):
                    st.warning(
                        "An invoice identifier could not be verified. Enter the printed number manually."
                    )
        if not result.rows:
            if st.session_state.get(f"{prefix}_bisleri_invoices"):
                sync_bisleri_invoice_fields(st.session_state, prefix, [])
            st.session_state[f"{prefix}_failed_evidence_hash"] = signature
            st.warning("No clear trip details were found. Complete the form manually.")
            return
        if mode == 'ENTRY' and not parse_dtr_date(getattr(result.rows[0], 'date', '')):
            st.session_state[f'{prefix}_date'] = None
            st.warning('The invoice date could not be read reliably. Please select the printed invoice date before saving.')
        if mode == 'EXPENSE':
            apply_evidence_date(st.session_state, prefix, result.rows[0].date)
            if st.session_state.get(f'{prefix}_date') is None:
                st.warning('The expense date could not be read reliably. Select the date from the receipt before saving.')
        if mode == "ENTRY" and (bisleri_invoices or st.session_state.get(f"{prefix}_bisleri_invoices")):
            sync_bisleri_invoice_fields(st.session_state, prefix, bisleri_invoices)
        if bisleri_invoice_detected:
            st.session_state[f"{prefix}_bisleri_invoice_detected"] = True
        if shipment_brand:
            st.session_state[f"{prefix}_shipment_invoice_brand"] = shipment_brand
        if mode == "ENTRY" and current_user == "Vijay":
            row = result.rows[0]
            master = master_customer(row.delivery_customer_code)
            if master:
                row.customer_name, row.to_location = master[:2]
            else:
                row.to_location = canonical_vijay_location(row.delivery_address or row.to_location)
            row.from_location = normalize_origin(row.from_location)
            if row.cases is None and row.jars is None:
                st.warning("Product quantities could not be read. Review the printed Qty column and enter Case and Jar.")
        expense_keys = {
            "route_expense": "category_0", "bill_discounting": "category_1", "salary": "category_2",
            "driver_salary": "category_3", "rent": "category_4", "office_general_expenses": "category_5",
            "conveyance": "category_6", "emi": "category_7", "insurance": "category_8",
            "vehicle_tax": "category_9", "repair_maintenance": "category_10", "interest": "category_11",
            "beneficiary_name": "beneficiary", "vehicle_number": "vehicle",
        }
        for field, value in result.rows[0].model_dump().items():
            if field in ("invoice_numbers", "items", "is_saint_gobain_invoice", "is_bisleri_tax_invoice"):
                continue
            if field == "shipment_number" and not shipment_brand:
                continue
            if field == "unloading_charges" and not bisleri_invoice_detected:
                continue
            if bisleri_invoices and field in ("invoice_number", "cases", "jars"):
                continue
            if value not in (None, "") and should_autofill_field(mode, field):
                state_field = expense_keys.get(field, field) if mode == "EXPENSE" else field
                state_key = f"{prefix}_{state_field}"
                current = st.session_state.get(state_key)
                blank = current in (None, "", 0, 0.0) or (field == "date" and current == dt.date.today())
                if blank:
                    if field == 'date' and parse_dtr_date(value) and parse_dtr_date(value) < OPERATIONS_START:
                        st.session_state[state_key] = None
                        st.warning('The extracted date is before 2026. Please select the correct operational date before saving.')
                        continue
                    if field == "date" and mode == "ENTRY" and current_user == "Ashok":
                        resolved = parse_month_date(value, dt.date.today())
                        if resolved is None:
                            st.warning("The evidence date is outside the current month. Please select the correct trip date before saving.")
                        st.session_state[state_key] = resolved
                    elif mode == "ENTRY" and current_user != "Vijay" and field in {"from_location", "to_location"}:
                        st.session_state[state_key] = canonical_location(value, KNOWN_LOCATIONS)
                    else:
                        st.session_state[state_key] = as_date(value) if field == "date" else value
        # Older cached AI responses used one combined identifier. Preserve it
        # as an invoice only when neither explicit field was extracted.
        if mode == "ENTRY":
            extracted_invoices = normalized_invoice_numbers(result.rows[0].invoice_numbers)
            if extracted_invoices:
                st.session_state[f"{prefix}_invoice_numbers"] = extracted_invoices
            legacy = clean_text(getattr(result.rows[0], "lr_invoice_number", ""))
            if legacy and not clean_text(st.session_state.get(f"{prefix}_invoice_number")) and not clean_text(st.session_state.get(f"{prefix}_lr_number")):
                st.session_state[f"{prefix}_invoice_number"] = legacy
            if current_user == 'Vijay':
                st.session_state[f'{prefix}_lr_number'] = combined_invoice_number([
                    *result.rows[0].invoice_numbers,
                    st.session_state.get(f'{prefix}_invoice_number'),
                ])
            missing_fields = [field.replace('_', ' ').title() for field in PRIORITY_FIELDS
                              if not clean_text(st.session_state.get(f'{prefix}_{field}'))]
            if missing_fields:
                st.warning('Please complete fields that could not be read reliably: ' + ', '.join(missing_fields))
            if clean_text(getattr(result.rows[0], 'review_notes', '')):
                st.caption(result.rows[0].review_notes)
        st.success("Form populated from the evidence. Please review every field before saving.")
        st.session_state[f"{prefix}_evidence_hash"] = signature
        st.session_state.pop(f"{prefix}_failed_evidence_hash", None)
    except Exception as exc:
        if st.session_state.get(f"{prefix}_bisleri_invoices"):
            sync_bisleri_invoice_fields(st.session_state, prefix, [])
        st.session_state[f"{prefix}_failed_evidence_hash"] = signature
        st.error(f"Could not auto-fill the form: {exc}")


def retry_evidence(prefix):
    st.session_state.pop(f"{prefix}_evidence_hash", None)
    st.session_state.pop(f"{prefix}_failed_evidence_hash", None)


def capture_photo(column, prefix, disabled=False):
    """Native JPEG camera capture uses the same intake path as file uploads."""
    enabled = column.toggle('Take a photo in the app', key=f'{prefix}_camera_enabled', disabled=disabled)
    if not enabled:
        return None
    return column.camera_input('Take and confirm a photo', key=f'{prefix}_camera', disabled=disabled)


def file_values(files, preferred_filename=None):
    evidence_files = [f for f in files if f["mime_type"].startswith("image/") or f["mime_type"] == "application/pdf"]
    source = next((f for f in evidence_files if f["filename"] == preferred_filename), None)
    source = source or (evidence_files[-1] if evidence_files else None)
    return {"source_filename": source["filename"] if source else "", "source_mime_type": source["mime_type"] if source else "", "source_image": source["data"] if source else None}


def trip_freight(values):
    """Apply unloading to own-workflow revenue or outside transporter freight."""
    revenue = values["revenue"]
    transporter = float(applicable_transporter_freight(
        values["ownership_type"], values["transporter_freight"],
    ))
    unloading = number(values.get("unloading_charges"))
    if unloading:
        if values.get("simplified") or is_own_vehicle(values["ownership_type"]):
            revenue = round(number(revenue) + unloading, 2)
        else:
            transporter = round(transporter + unloading, 2)
    return revenue, transporter


def trip_payload(v, files, invoice_filename=None):
    if v.get('custom_company_name') and is_saint_gobain_name(v.get('company_name')):
        raise ValueError('Select Saint Gobain - Gyproc or Saint Gobain - Weber.')
    if v.get('company_name') == 'Empty Vehicle' and not all(clean_text(v.get(field)) for field in
            ('vehicle_number', 'from_location', 'to_location')):
        raise ValueError('Truck No., From, and To are required for an Empty Vehicle trip.')
    if not v.get("trip_upload") and v.get('company_name') != 'Empty Vehicle' and not clean_text(v.get('invoice_number')):
        raise ValueError('Invoice number is required before saving a trip.')
    if v.get('date') is None or v['date'] < OPERATIONS_START:
        raise ValueError('Choose a date in 2026 or later.')
    ton_invoice = contains_ton_invoice(v.get("invoice_number"))
    if ton_invoice or current_user == "Vijay":
        v = {**v, "company_name": BISLERI_COMPANY, "custom_company_name": False}
    if ton_invoice:
        v["customer_name"] = BISLERI_COMPANY
    if current_user == 'Vijay':
        v = {**v, 'lr_number': v['invoice_number']}
    company = clean_text(v['company_name']) if v.get('custom_company_name') else canonical_company(v["company_name"], KNOWN_COMPANIES)
    origin = clean_text(v["from_location"])
    destination = clean_text(v["to_location"])
    capacity = canonical_vehicle_capacity(v["vehicle_capacity"])
    vehicle_number = canonical_vehicle_number(v["vehicle_number"])
    transporter_name = canonical_transporter_name(v["transporter_name"], current_user)
    remarks = trip_auto_remark(vehicle_number, origin, destination, capacity, v["date"])
    payments = {name: number(v[field]) for name, field in PAYMENT_FIELDS.items()}
    billtee = number(v["billtee"])
    repairs_maintenance = number(v.get("repairs_maintenance"))
    toll_expense = number(v.get("toll_expense"))
    revenue, transporter_freight = trip_freight(v)
    if current_user == "Vijay":
        finance = vijay_finance_summary(
            revenue, v["upi"], v["diesel_advance"], v["cash_advance"],
            v["rtgs_advance"], toll_expense, billtee,
        )
        total, total_advance, balance = (
            finance["total_expense"], finance["total_advance"], finance["profit_loss"],
        )
    elif v.get("simplified"):
        total = sum(payments.values()) + toll_expense + repairs_maintenance
        total_advance = total
        if current_user == 'Ajit':
            total += number(v.get('halting_charges')) + number(v.get('loading_charges'))
        balance = number(revenue) - total
    else:
        summary = advance_summary(transporter_freight, *payments.values(), billtee)
        total, balance = float(summary["total_advance"]), float(summary["balance_payable"])
        total_advance = total
    dtr = {
        "Branch": v["branch"], "Compnay Name": company, "Date": v["date"], "Driver Name": clean_text(v.get('driver_name')), "Vehicle No.": vehicle_number,
        "Vehicle Type": capacity, "Own/Outside Veh.": v["ownership_type"], "From": origin,
        "To": destination, "LR No.": v["lr_number"], "Invoice No.": v["invoice_number"],
        "Customer Name": clean_text(v.get("customer_name")),
        "Revenue": revenue, "Transporter Freight": transporter_freight, "RTGS ADVANCE": v["rtgs_advance"],
        "Cash Adv.": v["cash_advance"], "UPI": v["upi"], "Diesel Adv.": v["diesel_advance"], "Billtee": billtee, "Total Adv.": total_advance,
        "Diesel Qty": number(v.get("diesel_quantity")), "Diesel Rate": number(v.get("diesel_rate")),
        "Balance Amt.": balance, "Toll Expense": toll_expense, "Repairs & Maintenance": repairs_maintenance,
        "Repair Reason": clean_text(v.get("repair_reason")), "Benificiary Name": v["beneficiary_name"],
        "Diesel Pump Name": v["diesel_pump_name"], "Card Name": v["card_name"],
        "Transporter Name": transporter_name, "Veh Placed by": canonical_vehicle_placer(v["vehicle_placed_by"]), "Remark": remarks,
    }
    if shipment := clean_text(v.get("shipment_number")):
        dtr["Shipment No."] = shipment
    if v.get("unloading_charges") is not None:
        dtr["Unloading Charges"] = v["unloading_charges"]
        if v.get("simplified") or is_own_vehicle(v["ownership_type"]):
            dtr["_unloading_in_revenue"] = True
    if v.get('custom_company_name'):
        dtr['_custom_company_name'] = True
    if current_user == "Ashok":
        dtr["_beneficiary_profile_version"] = 2
    if current_user in {'Vijay', 'Ajit'} or 'cases' in v:
        dtr.update({'Case':v.get('cases'), 'Jar':v.get('jars')})
    for index, (invoice, cases, jars) in enumerate(v.get("bisleri_invoice_details", []), 1):
        dtr.update({f"Invoice No. {index}": invoice, f"Case {index}": cases, f"Jar {index}": jars})
    if 'cardholders_name' in v:
        dtr['Cardholders Name'] = clean_text(v.get('cardholders_name'))
    rtgs = {"BNF_NAME": v["beneficiary_name"], "BENE_ACC_NO": v["beneficiary_account_number"], "BENE_IFSC": v["beneficiary_ifsc_code"], "AMOUNT": v["rtgs_advance"], "REMARK": remarks, "Origin Area": v["branch"]}
    return {
        "report_scope": "Both", "trip_date": v["date"], "vehicle_number": vehicle_number, "vehicle_type": capacity,
        "ownership_type": v["ownership_type"], "from_location": origin, "to_location": destination,
        "company_name": company, "branch": v["branch"], "invoice_number": v["invoice_number"],
        "beneficiary_name": v["beneficiary_name"], "transporter_name": transporter_name, "amount": total,
        "payment_mode": ", ".join([
            *(name for name, amount in payments.items() if amount),
            *(["Toll Expense"] if toll_expense else []),
            *(["Billtee"] if billtee else []),
        ]), "revenue": revenue,
        "transporter_freight": transporter_freight, "rtgs_advance": v["rtgs_advance"], "cash_advance": v["cash_advance"],
        "upi": v["upi"], "diesel_quantity": number(v.get("diesel_quantity")) or None,
        "diesel_advance": v["diesel_advance"], "total_advance": total_advance,
        "balance_amount": balance, "status": "Verified", "notes": remarks,
        "dtr_data": dtr, "rtgs_data": rtgs, **file_values(files, invoice_filename),
    }


def expense_payload(v, files):
    payments = {name: number(v[field]) for name, field in PAYMENT_FIELDS.items()}
    card = number(v.get("card"))
    categories = {name: number(v.get(name)) for name in ALL_DIRECT_EXPENSE_COLUMNS}
    return {
        "report_scope": "Expense", "trip_date": v["date"], "vehicle_number": canonical_vehicle_number(v["vehicle_number"]),
        "vehicle_type": canonical_vehicle_capacity(v["vehicle_capacity"]), "ownership_type": v["ownership_type"],
        "branch": v["branch"], "invoice_number": clean_text(v.get("invoice_number")),
        "beneficiary_name": v["beneficiary_name"], "expense_type": ", ".join(k for k, val in categories.items() if val),
        "amount": sum(categories.values()), "payment_mode": ", ".join([*(k for k, val in payments.items() if val), *(["Card"] if card else [])]),
        "rtgs_advance": payments["RTGS"], "cash_advance": payments["Cash"], "upi": payments["UPI"],
        "diesel_advance": payments["Diesel"], "total_advance": sum(payments.values()) + card, "notes": plain_remark(v["remarks"]),
        "status": "Verified", "dtr_data": {
            "Invoice No.": clean_text(v.get("invoice_number")),
            "Driver Name": clean_text(v.get("driver_name")),
            "categories": categories, "payments": {**payments, "Card": card},
            "periods": {
                category: serialize_period(v.get(f"{category}_period"))
                for category in PERIOD_EXPENSE_CATEGORIES if number(v.get(category))
            },
            "Diesel Pump Name": v["diesel_pump_name"], "Card Name": v["card_name"],
            "Cardholders Name": clean_text(v.get("cardholders_name")),
        }, "rtgs_data": {
            "BENE_ACC_NO": clean_text(v["beneficiary_account_number"]),
            "BENE_IFSC": clean_text(v["beneficiary_ifsc_code"]),
        }, **file_values(files),
    }


def is_vijay_workbook_record(row):
    return row.get("created_by") == "Vijay" and bool(unpack(row.get("dtr_data")).get("_vijay_workbook"))


def vijay_workbook_payload(values):
    is_expense = values["is_expense"]
    values = {**values, "branch": canonical_branch(values["branch"])}
    payload = expense_payload(values, []) if is_expense else trip_payload(values, [])
    payload.update(created_by="Vijay", payment=values["payment"])
    dtr = payload["dtr_data"]
    dtr["_vijay_workbook"] = True
    if not is_expense and (values.get("document_id") or values.get("trip_upload")):
        dtr[DOCUMENT] = values.get("document_id", "")
    if values.get("trip_upload"):
        payload["rtgs_data"] = {}
        dtr["_vijay_trip_upload"] = True
    if is_expense:
        dtr.update({"Diesel Qty": values["diesel_quantity"], "Diesel Rate": values["diesel_rate"]})
        payload["diesel_quantity"] = values["diesel_quantity"] or None
        payload["company_name"] = values["company_name"]
    else:
        payload["report_scope"] = "DTR"
        dtr["LR No."] = values["lr_number"] or values["invoice_number"]
        additional_cost = values["repairs_maintenance"]
        if values.get("trip_upload") or values.get("unloading_expense"):
            unloading = values["unloading_expense"]
            dtr["Unloading Expense"] = unloading
            additional_cost += unloading
            if unloading:
                payload["payment_mode"] = ", ".join(filter(None, (payload["payment_mode"], "Unloading Expense")))
        payload["amount"] += additional_cost
        payload["balance_amount"] -= additional_cost
        dtr["Balance Amt."] = payload["balance_amount"]
        if values["remarks"]:
            payload["notes"] = dtr["Remark"] = values["remarks"]
    return payload


def page_intro(kicker, title, description, icon):
    eyebrow = f'<div class="eyebrow">{kicker}</div>' if kicker else ""
    st.markdown(
        f"""<div class="page-intro"><div class="page-icon">{icon}</div><div>
        {eyebrow}<h2>{title}</h2><p>{description}</p>
        </div></div>""", unsafe_allow_html=True,
    )


def workflow_steps(items, active=0):
    steps = "".join(
        f'<div class="flow-step {"active" if index == active else ""}"><span>{index + 1}</span>{item}</div>'
        for index, item in enumerate(items)
    )
    st.markdown(f'<div class="flow-strip">{steps}</div>', unsafe_allow_html=True)


def apply_memory(prefix, fields):
    """Suggestions only fill blanks; they never replace evidence or user values."""
    for field, value in fields.items():
        key = f"{prefix}_{field}"
        if st.session_state.get(key) in (None, "", 0, 0.0):
            st.session_state[key] = value[0]


def memory_prompt(prefix, title, source, suggestion, field_names):
    usable = {field: suggestion[field] for field in field_names if field in suggestion}
    missing = {field: value for field, value in usable.items() if st.session_state.get(f"{prefix}_{field}") in (None, "", 0, 0.0)}
    if not missing:
        return
    labels = {
        "vehicle_capacity": "Capacity", "transporter_name": "Transporter", "ownership_type": "Ownership",
        "vehicle_placed_by": "Placed by", "branch": "Branch", "beneficiary_account_number": "Account",
        "beneficiary_ifsc_code": "IFSC",
    }
    details = "".join(f'<span><b>{labels.get(field, field.title())}</b> {value[0]} · {value[1]} saved</span>' for field, value in missing.items())
    st.markdown(f'<div class="memory-card"><div><small>BUSINESS MEMORY</small><strong>{title}</strong><p>{details}</p></div></div>', unsafe_allow_html=True)
    st.button("Apply suggestion", key=f"memory_{prefix}_{source}", on_click=apply_memory, args=(prefix, missing), icon="✨")


def update_diesel_details(prefix, changed):
    # The payment amount stays authoritative; derive the other fuel detail.
    amount = number(st.session_state.get(f'{prefix}_diesel_advance'))
    value = number(st.session_state.get(f'{prefix}_{changed}'))
    target = 'diesel_quantity' if changed == 'diesel_rate' else 'diesel_rate'
    if amount > 0 and value > 0:
        st.session_state[f'{prefix}_{target}'] = round(amount / value, 2)


def update_manish_diesel(prefix, changed):
    from decimal import Decimal, ROUND_HALF_UP
    rate = st.session_state.get(f'{prefix}_diesel_rate')
    quantity = st.session_state.get(f'{prefix}_diesel_quantity')
    st.session_state[f'{prefix}_diesel_advance'] = (
        float((Decimal(str(rate)) * Decimal(str(quantity))).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
        if rate is not None and quantity is not None else None
    )


def trip_location_selector(column, label, prefix, field, extra_options=()):
    key = f"{prefix}_{field}"
    selected = clean_text(st.session_state.get(key))
    if current_user == "Nitish" and field == "from_location":
        # Only the approved depots are valid for Nitish's new trips.
        # A stale draft or OCR result outside this list must be reviewed,
        # not silently retained or mapped to a different depot.
        options = ["Talegaon", "Shirwal", "Pirangut", "Wadki"]
        approved = {location.casefold(): location for location in options}.get(selected.casefold())
        if selected and not approved:
            column.caption("Select one of your four approved From locations.")
        if key in st.session_state:
            st.session_state[key] = approved
        return column.selectbox(label, options, index=options.index(approved) if approved else None,
                                key=key, accept_new_options=False, placeholder="Select a location") or ""
    options = sorted(set(KNOWN_LOCATIONS) | set(extra_options), key=str.casefold) if extra_options else KNOWN_LOCATIONS
    if selected:
        selected = next((location for location in options if location.casefold() == selected.casefold()), selected)
        if selected not in options:
            options = [*options, selected]
        st.session_state[key] = selected
    return column.selectbox(
        label, options, index=options.index(selected) if selected else None, key=key,
        accept_new_options=True, placeholder="Type or select a location",
    ) or ""


def trip_form(prefix, memory, allowed_branches=None, simplified=False, layout_targets=None, has_upload=False):
    v = {}
    normalization = {
        "company_name": lambda value: canonical_company(value, KNOWN_COMPANIES),
        "vehicle_capacity": canonical_vehicle_capacity,
        "vehicle_number": canonical_vehicle_number,
    }
    for field, normalizer in normalization.items():
        key = f"{prefix}_{field}"
        if clean_text(st.session_state.get(key)):
            st.session_state[key] = normalizer(st.session_state[key])
    if current_user == "Vijay":
        st.session_state[f"{prefix}_company_name"] = BISLERI_COMPANY
        st.session_state[f"{prefix}_vehicle_number"] = resolve_vijay_vehicle_number(
            st.session_state.get(f"{prefix}_vehicle_number"),
        )
        st.session_state[f"{prefix}_from_location"] = normalize_origin(
            st.session_state.get(f"{prefix}_from_location"),
        ) or None
        st.session_state[f"{prefix}_ownership_type"] = "Own"
    sid_preview = current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}
    if sid_preview:
        left, right = st.columns(2, gap="small")
        basic_panel = left.container(border=True, key="sid_basic_panel")
        vehicle_panel = right.container(border=True, key="sid_vehicle_panel")
        beneficiary_panel = right.container(border=True, key="sid_beneficiary_panel") if current_user != 'Manish' else nullcontext()
        payment_panel = st.container(border=True, key="sid_payment_panel")
    with basic_panel if sid_preview else nullcontext():
        st.markdown(section_heading("Basic Information", "calendar") if sid_preview else "#### 1. Basic information", unsafe_allow_html=sid_preview)
        c1, c2 = st.columns(2)
        branch_key = f"{prefix}_branch"
        available_branches = ("Wada", "Pune") if current_user == "Ajit" else (allowed_branches or BRANCHES)
        if current_user == "Vijay" and "Andheri" in available_branches:
            st.session_state[branch_key] = "Andheri"
        branch_lookup = {branch.casefold(): branch for branch in available_branches}
        current_branch = branch_lookup.get(clean_text(st.session_state.get(branch_key)).casefold(), "")
        if st.session_state.get(branch_key) != current_branch:
            st.session_state[branch_key] = current_branch
        branch_choices = ["", *available_branches]
        date_options = {"min_value": OPERATIONS_START}
        previous_date = parse_dtr_date(st.session_state.get(f"{prefix}_date"))
        if previous_date and previous_date < OPERATIONS_START:
            st.session_state[f"{prefix}_date"] = None
            st.warning("Choose a trip date in 2026 or later.")
        v['date'] = c1.date_input("Date *", value=st.session_state.get(f"{prefix}_date", dt.date.today()), format="DD/MM/YYYY", key=f"{prefix}_date", **date_options)
        company_col, customer_col = st.columns(2)
        company_key = f"{prefix}_company_name"
        current_company = canonical_company(st.session_state.get(company_key), COMPANIES)
        extracted_invoices = normalized_invoice_numbers(st.session_state.get(f"{prefix}_invoice_numbers", []))
        split_count = len(st.session_state.get(f"{prefix}_bisleri_invoices", []))
        sg_company = "saintgobain" in re.sub(r"[^a-z]", "", current_company.lower())
        invoice_count = max(
            2 if sg_company else 1, split_count,
            len(extracted_invoices) if current_user == "Vijay" or sg_company else 0,
            int(st.session_state.get(f"{prefix}_invoice_slots", 1)),
        )
        ton_company = any(
            contains_ton_invoice(
                st.session_state.get(f"{prefix}_invoice_number" + (f"_{index + 1}" if index else ""))
                or (extracted_invoices[index] if index < len(extracted_invoices)
                    and (current_user == "Vijay" or sg_company) else "")
            )
            for index in range(invoice_count)
        )
        company_options = [BISLERI_COMPANY] if current_user == "Vijay" else company_choices(normalization_rows, CUSTOM_COMPANIES)
        unrecognized_company = bool(current_company and current_company not in company_options and current_company != ADD_NEW)
        if current_company not in company_options:
            current_company = ''
        st.session_state[company_key] = current_company
        if ton_company and current_user != "Vijay":
            selected_company = company_col.text_input("Company name", value=BISLERI_COMPANY, disabled=True,
                                                      key=f"{prefix}_ton_company")
        else:
            selected_company = company_col.selectbox(
                'Company name', company_options, key=company_key, disabled=current_user == "Vijay",
                format_func=lambda name: 'Select company' if not name else name,
            )
        v['company_name'] = (company_col.text_input('New company name', key=f'{prefix}_new_company_name').strip()
                             if selected_company == ADD_NEW else selected_company)
        v['custom_company_name'] = selected_company == ADD_NEW and bool(v['company_name'])
        v['invalid_new_company'] = v['custom_company_name'] and is_saint_gobain_name(v['company_name'])
        if v['invalid_new_company']:
            st.error('Select Saint Gobain - Gyproc or Saint Gobain - Weber from the list.')
        if selected_company == '' and unrecognized_company:
            st.warning('Review the extracted company and select one of the approved names.')
        if v['company_name'] == 'Empty Vehicle':
            v['from_location'] = trip_location_selector(c1, 'From *', prefix, 'from_location')
            v['to_location'] = trip_location_selector(c2, 'To *', prefix, 'to_location')
            v['vehicle_number'] = st.text_input('Truck No. *', key=f'{prefix}_vehicle_number')
            v.update({field: '' for field in ('customer_name','lr_number','invoice_number','vehicle_capacity',
                'ownership_type','driver_name','vehicle_placed_by','beneficiary_name','transporter_name',
                'beneficiary_account_number','beneficiary_ifsc_code','diesel_pump_name','card_name','repair_reason')})
            v.update({field: 0 for field in ('revenue','transporter_freight','rtgs_advance','cash_advance',
                'upi','diesel_advance','billtee','toll_expense','repairs_maintenance')})
            v.update({'branch':'', 'simplified':True})
            if layout_targets is not None:
                layout_targets['save'] = st
            return v
        v['branch'] = c2.selectbox("Branch *", branch_choices, index=branch_choices.index(current_branch), key=branch_key, placeholder="Select a branch")
        c1, c2 = st.columns(2)
        v["from_location"] = trip_location_selector(c1, "From *", prefix, "from_location", DEPOTS if current_user == "Vijay" else ())
        v["to_location"] = trip_location_selector(c2, "To *", prefix, "to_location")
        c1, c2 = st.columns(2)
        lr_key = f"{prefix}_lr_number"
        if current_user != 'Vijay':
            v["lr_number"] = c1.text_input("LR number", key=lr_key, placeholder="e.g., LR-12234")
        saint_gobain = 'saintgobain' in re.sub(r'[^a-z]', '', clean_text(v.get('company_name')).lower())
        if has_upload and selected_company and selected_company == st.session_state.get(f"{prefix}_shipment_invoice_brand"):
            v["shipment_number"] = st.text_input("Shipment No. (Only for SG)", key=f"{prefix}_shipment_number")
        if has_upload and st.session_state.get(f"{prefix}_bisleri_invoice_detected") and "bisleri" in selected_company.casefold():
            unloading_key = f"{prefix}_unloading_charges"
            parsed = freight_amount(st.session_state.get(unloading_key))
            if unloading_key in st.session_state:
                st.session_state[unloading_key] = parsed
            v["unloading_charges"] = st.number_input(
                "Unloading Charges", key=unloading_key, min_value=0.0, value=None,
            )
        bisleri_count = 0
        if current_user != "Vijay" and "bisleri" in v["company_name"].casefold():
            bisleri_count = len(st.session_state.get(f"{prefix}_bisleri_invoices", []))
        bisleri_slots = bisleri_count if bisleri_count > 1 else 0
        if current_user == "Vijay" or saint_gobain or bisleri_slots or (ton_company and invoice_count > 1):
            invoice_slots = bisleri_slots or invoice_count
            invoice_values = []
            for index in range(invoice_slots):
                key = f"{prefix}_invoice_number" if index == 0 else f"{prefix}_invoice_number_{index + 1}"
                if not bisleri_slots and index < len(extracted_invoices) and not clean_text(st.session_state.get(key)):
                    st.session_state[key] = extracted_invoices[index]
                if saint_gobain or bisleri_slots:
                    label = f"Invoice No. {index + 1}" + (" *" if saint_gobain and index == 0 else "")
                else:
                    label = "Invoice number *" if index == 0 else f"Invoice number {index + 1}"
                invoice_values.append(c2.text_input(
                    label, key=key, placeholder="e.g., 9102085603" if saint_gobain else "e.g., MUMCIN270034867",
                ))
            v["invoice_number"] = combined_invoice_number(invoice_values)
            if bisleri_slots:
                v["incomplete_bisleri_invoices"] = len(normalized_invoice_numbers(invoice_values)) != bisleri_slots or len({
                    clean_text(value).upper() for value in invoice_values
                }) != bisleri_slots
        else:
            v["invoice_number"] = c2.text_input("Invoice number *", key=f"{prefix}_invoice_number", placeholder="e.g., INV-10595976")
        if current_user == "Vijay":
            customers = saved_customers(normalization_rows)
        if contains_ton_invoice(v["invoice_number"]):
            v["customer_name"] = customer_col.text_input(
                "Customer Name", value=BISLERI_COMPANY, disabled=True, key=f"{prefix}_ton_customer",
            )
            if f"{prefix}_customer_name" in st.session_state:
                # Keep an existing customer draft available if the invoice is corrected.
                st.session_state[f"{prefix}_customer_name"] = st.session_state[f"{prefix}_customer_name"]
        elif current_user == "Vijay":
            customer_key = f"{prefix}_customer_name"
            names = {entry[0] for entry in freight_master().values()} | {name for name, _ in customers}
            selected = clean_text(st.session_state.get(customer_key))
            options = sorted((names | {selected}) - {""}, key=str.casefold)
            v["customer_name"] = customer_col.selectbox(
                "Customer Name", options, index=options.index(selected) if selected else None,
                key=customer_key, accept_new_options=True, placeholder="Type or select a customer",
            ) or ""
        else:
            v["customer_name"] = customer_col.text_input("Customer Name", key=f"{prefix}_customer_name", placeholder="e.g., Shraddha Enterprises", help="The party receiving the goods, as shown under Ship To / Consignee on the invoice.")
        if current_user == 'Vijay':
            st.session_state[lr_key] = v['invoice_number']
            c1.text_input('LR number', key=lr_key, disabled=True, help='Automatically follows the invoice number.')
            v['lr_number'] = v['invoice_number']
    with vehicle_panel if sid_preview else nullcontext():
        st.markdown(section_heading("Vehicle Information", "truck") if sid_preview else "#### 2. Vehicle information", unsafe_allow_html=sid_preview)
        c1, c2, c3 = st.columns(3)
        v["vehicle_number"] = c1.text_input(
            "Vehicle number *", key=f"{prefix}_vehicle_number", placeholder="e.g., MH14JL9818",
        )
        if current_user == 'Vijay':
            capacity_key = f'{prefix}_vehicle_capacity'
            capacity_options = ['', '9 MT', '10 MT']
            capacity = canonical_vehicle_capacity(st.session_state.get(capacity_key))
            st.session_state[capacity_key] = capacity if capacity in capacity_options else ''
            v['vehicle_capacity'] = c2.selectbox(
                'Vehicle capacity', capacity_options, key=capacity_key,
                index=capacity_options.index(st.session_state[capacity_key]),
                placeholder='Type or select 9 MT / 10 MT',
            )
        else:
            v["vehicle_capacity"] = c2.text_input("Vehicle capacity", key=f"{prefix}_vehicle_capacity", placeholder="e.g., 20MT")
        choices = ["", "Own", "Outside"]
        current = st.session_state.get(f"{prefix}_ownership_type", "")
        v["ownership_type"] = c3.selectbox(
            "Own or outside", choices, index=choices.index(current) if current in choices else 0,
            key=f"{prefix}_ownership_type", disabled=current_user == "Vijay",
        )
        own_workflow = simplified or is_own_vehicle(v["ownership_type"])
        v["simplified"] = own_workflow
        if current_user == 'Manish':
            driver_names = sorted({clean_text(unpack(row.get('dtr_data')).get('Driver Name'))
                                   for row in normalization_rows} - {''}, key=str.casefold)
            driver_key = f'{prefix}_driver_name'
            current_driver = clean_text(st.session_state.get(driver_key))
            driver_options = ['', *driver_names]
            if current_driver and current_driver not in driver_options:
                driver_options.append(current_driver)
            v['driver_name'] = st.selectbox('Driver name', driver_options, key=driver_key,
                accept_new_options=True, placeholder='Select or type a driver name')
        else:
            v['driver_name'] = clean_text(st.session_state.get(f'{prefix}_driver_name'))
        if bisleri_slots:
            case_col, jar_col = st.columns(2)
            details = []
            for index, invoice in enumerate(invoice_values, 1):
                suffix = f"_{index}" if index > 1 else ""
                cases = case_col.number_input(f"Case {index}", min_value=0.0, value=None, key=f"{prefix}_cases{suffix}")
                jars = jar_col.number_input(f"Jar {index}", min_value=0.0, value=None, key=f"{prefix}_jars{suffix}")
                details.append((clean_text(invoice), cases, jars))
            v["bisleri_invoice_details"] = details
            for field, quantity_index in (("cases", 1), ("jars", 2)):
                quantities = [detail[quantity_index] for detail in details if detail[quantity_index] is not None]
                v[field] = sum(quantities) if quantities else None
        elif current_user in {'Vijay', 'Ajit'} or bisleri_count == 1:
            case_col, jar_col = st.columns(2)
            v['cases'] = case_col.number_input('Case', min_value=0.0, value=None, key=f'{prefix}_cases', placeholder='')
            v['jars'] = jar_col.number_input('Jar', min_value=0.0, value=None, key=f'{prefix}_jars', placeholder='')
        placer_key = f"{prefix}_vehicle_placed_by"
        st.session_state[placer_key] = canonical_vehicle_placer(st.session_state.get(placer_key, ""))
        if st.session_state[placer_key] not in ('', *CANONICAL_VEHICLE_PLACERS):
            st.session_state[placer_key] = ''
        v["vehicle_placed_by"] = st.selectbox(
            "Vehicle placed by", ['', *CANONICAL_VEHICLE_PLACERS], key=placer_key,
        )
        memory_prompt(prefix, f"Known setup for {v['vehicle_number']}", f"vehicle_{v['vehicle_number']}", recall(memory, "vehicles", v["vehicle_number"]), ["vehicle_capacity", "transporter_name", "ownership_type"])
        memory_prompt(prefix, f"Known branch for {v['company_name']}", f"company_{v['company_name']}", recall(memory, "companies", v["company_name"]), ["branch"])
    with beneficiary_panel if sid_preview else nullcontext():
        show_beneficiary = not own_workflow or current_user == "Vijay"
        if not show_beneficiary:
            v.update({"beneficiary_name": "", "transporter_name": "", "beneficiary_account_number": "", "beneficiary_ifsc_code": ""})
        else:
            st.markdown(section_heading("Beneficiary Details", "person") if sid_preview else "#### 3. Beneficiary details", unsafe_allow_html=sid_preview)
            c1, c2 = st.columns(2)
            if current_user == "Vijay":
                transporter_key = f"{prefix}_transporter_name"
                if st.session_state.get(transporter_key) not in ("", *VIJAY_TRANSPORTER_PROFILES):
                    st.session_state[transporter_key] = ""
                v["transporter_name"] = c1.selectbox(
                    "Transporter name", ["", *VIJAY_TRANSPORTER_PROFILES],
                    key=transporter_key, placeholder="Select a transporter",
                    on_change=apply_vijay_transporter_profile, args=(prefix,),
                )
                v["beneficiary_name"] = beneficiary_selector(prefix, c2, memory, v["transporter_name"])
            else:
                option_memory = historical_business_memory if current_user == "Ashok" else memory
                v["transporter_name"] = transporter_selector(prefix, c1, option_memory, current_user)
                v["beneficiary_name"] = beneficiary_selector(prefix, c2, memory, v["transporter_name"])
            c1, c2 = st.columns(2)
            v["beneficiary_account_number"] = c1.text_input("Account number", key=f"{prefix}_beneficiary_account_number", placeholder="e.g., 0206101019660")
            v["beneficiary_ifsc_code"] = c2.text_input("IFSC code", key=f"{prefix}_beneficiary_ifsc_code", placeholder="e.g., ICIC0001234")
            associated = recall(memory, "transporter_beneficiaries", v["transporter_name"])
            beneficiary_memory = associated.get(re.sub(r"[^A-Z0-9]", "", v["beneficiary_name"].upper()), {})
            beneficiary_memory = {"beneficiary_account_number" if key == "account_number" else "beneficiary_ifsc_code" if key == "ifsc" else key: value for key, value in beneficiary_memory.items()}
            memory_prompt(prefix, f"Known beneficiary details for {v['beneficiary_name']}", f"beneficiary_{v['beneficiary_name']}", beneficiary_memory, ["beneficiary_account_number", "beneficiary_ifsc_code"])
    with payment_panel if sid_preview else nullcontext():
        st.markdown(section_heading("Payment Details", "coins") if sid_preview else f"#### {'4' if show_beneficiary else '3'}. Payment details", unsafe_allow_html=sid_preview)
        if sid_preview:
            fuel_visible = number(st.session_state.get(f"{prefix}_diesel_advance")) > 0
            holder_visible = fuel_visible and clean_text(st.session_state.get(f"{prefix}_diesel_pump_name")).casefold() in ('reliance', 'iocl')
            freight_target = st.container(key='ajit_freight_inputs') if current_user in {'Ajit', 'Manish'} else st
            sid_payment_columns = freight_target.columns((1 if own_workflow else 2) if current_user in {'Ajit', 'Manish'} else 7 + (3 if fuel_visible else 0) + int(holder_visible), gap="small")
        if own_workflow:
            revenue_target = sid_payment_columns[0] if sid_preview else st
            revenue_key = f"{prefix}_revenue"
            if current_user == "Vijay":
                rate = revenue_freight(
                    v["customer_name"], v["from_location"], v["to_location"], v["date"],
                    v["invoice_number"], customers, st.session_state.get(f"{prefix}_delivery_customer_code"),
                ) if "bisleri" in v["company_name"].casefold() else None
                apply_revenue_suggestion(st.session_state, prefix, rate)
            v["revenue"] = revenue_target.number_input(
                "Revenue freight (₹)", min_value=0.0, value=None, placeholder="Enter revenue freight",
                key=revenue_key,
            )
            v["transporter_freight"] = 0.0
        else:
            c1, c2 = sid_payment_columns[:2] if sid_preview else st.columns(2)
            if current_user == "Vijay":
                revenue_key = f"{prefix}_revenue"
                if vijay_transporter_freight(st.session_state.get(revenue_key)) is None:
                    st.session_state[revenue_key] = None
                v["revenue"] = c1.selectbox(
                    "Revenue freight (₹)", [None, *VIJAY_FREIGHT_RATES], key=revenue_key,
                    format_func=lambda value: "Select revenue freight" if value is None else format_inr(value, 0),
                    on_change=apply_vijay_freight_rate, args=(prefix,),
                )
            else:
                v["revenue"] = c1.number_input("Revenue freight (₹)", min_value=0.0, value=None, placeholder="e.g., 50,000", key=f"{prefix}_revenue")
            own_vehicle = is_own_vehicle(v["ownership_type"])
            transporter_freight_key = f"{prefix}_transporter_freight"
            if own_vehicle:
                st.session_state[transporter_freight_key] = None
            v["transporter_freight"] = c2.number_input("Transporter freight (₹)", min_value=0.0, value=None, placeholder="Not applicable for own vehicles" if own_vehicle else "e.g., 38,000", disabled=own_vehicle or current_user == "Vijay", key=transporter_freight_key)
            if own_vehicle:
                c2.caption("Not applicable for an own vehicle.")
        if not sid_preview:
            st.caption("Enter amounts in every payment mode used.")
        if current_user == "Vijay":
            fields = [("Diesel", "diesel_advance"), ("UPI", "upi"), ("Cash", "cash_advance"),
                      ("RTGS", "rtgs_advance"), ("Toll Expense", "toll_expense"), ("Billtee", "billtee")]
            v["repairs_maintenance"], v["repair_reason"] = 0.0, ""
        elif simplified:
            fields = [("Diesel", "diesel_advance"), ("Route Expense (UPI)", "upi"),
                      ("Toll Expense", "toll_expense"), ("Repairs & Maintenance", "repairs_maintenance")]
            v["cash_advance"], v["rtgs_advance"], v["billtee"] = 0.0, 0.0, 0.0
        elif own_workflow:
            fields = [("Diesel", "diesel_advance"), ("Route Expense (UPI)", "upi"),
                      ("Cash", "cash_advance"), ("Toll Expense", "toll_expense"),
                      ("RTGS", "rtgs_advance"), ("Repairs & Maintenance", "repairs_maintenance")]
            v["billtee"] = 0.0
        else:
            fields = [("Diesel", "diesel_advance"), ("UPI", "upi"), ("Cash", "cash_advance"),
                      ("RTGS", "rtgs_advance"), ("Billtee", "billtee")]
            v["toll_expense"], v["repairs_maintenance"], v["repair_reason"] = 0.0, 0.0, ""
        manish_fuel = current_user == 'Manish'
        diesel_active = manish_fuel or number(st.session_state.get(f"{prefix}_diesel_advance")) > 0
        pump_key = f"{prefix}_diesel_pump_name"
        card_active = diesel_active and clean_text(st.session_state.get(pump_key)).casefold() in ("reliance", "iocl")
        if current_user in {'Ajit', 'Manish'}:
            columns = iter(st.container(key='ajit_payment_inputs').columns(len(fields) - int(manish_fuel)))
            fuel_panel = st.container(key='ajit_fuel_details') if diesel_active else None
            fuel_columns = iter(fuel_panel.columns(3 + int(manish_fuel) + int(card_active))) if diesel_active else None
        else:
            columns = iter(sid_payment_columns[1 if own_workflow else 2:] if sid_preview else st.columns(len(fields) + (3 if diesel_active else 0) + int(card_active)))
        v["diesel_quantity"], v["diesel_rate"] = None, None
        v["diesel_pump_name"], v["card_name"], v["cardholders_name"] = "", "", ""
        for label, field in fields:
            if not (manish_fuel and field == 'diesel_advance'):
                v[field] = next(columns).number_input(
                    f"{label} (₹)", min_value=0.0, value=None, placeholder="",
                    key=f"{prefix}_{field}",
                )
            if field == "diesel_advance" and diesel_active:
                detail_columns = fuel_columns if current_user in {'Ajit', 'Manish'} else columns
                v["diesel_rate"] = next(detail_columns).number_input("Diesel Rate (₹/L)", min_value=0.0,
                    value=None, key=f"{prefix}_diesel_rate", placeholder="",
                    on_change=update_manish_diesel if manish_fuel else update_diesel_details, args=(prefix, 'diesel_rate'))
                v["diesel_quantity"] = next(detail_columns).number_input("Diesel Qty (L)", min_value=0.0,
                    value=None, key=f"{prefix}_diesel_quantity", placeholder="",
                    on_change=update_manish_diesel if manish_fuel else update_diesel_details, args=(prefix, 'diesel_quantity'))
                if manish_fuel:
                    v['diesel_advance'] = next(detail_columns).number_input('Diesel (₹)', min_value=0.0,
                        value=None, key=f'{prefix}_diesel_advance', disabled=True, placeholder='')
                pumps = ["", "Reliance", "IOCL", "Gaurav", "Shree Balaji Petroleum", "Om Vinayak"]
                selected_pump = clean_text(st.session_state.get(pump_key))
                if selected_pump and selected_pump not in pumps:
                    pumps.append(selected_pump)
                v["diesel_pump_name"] = next(detail_columns).selectbox("Pump Name", pumps,
                    key=pump_key, accept_new_options=True, placeholder="Choose a pump")
                if card_active:
                    holders = ["", "Nikhil", "Vinod", "Ajit", "Altaf", "Nitish", "Nisar"]
                    holder_key = f"{prefix}_cardholders_name"
                    selected_holder = clean_text(st.session_state.get(holder_key))
                    if selected_holder and selected_holder not in holders:
                        holders.append(selected_holder)
                    v["cardholders_name"] = next(detail_columns).selectbox("Choose Cardholder Name", holders,
                        key=holder_key, accept_new_options=True, placeholder="Choose a cardholder")
                    v["card_name"] = v["cardholders_name"]
        if own_workflow and current_user != "Vijay":
            v["repair_reason"] = st.text_input("Reason", key=f"{prefix}_repair_reason",
                placeholder="e.g., Tyre puncture repair") if number(v["repairs_maintenance"]) > 0 else ""
            if number(v["repairs_maintenance"]) > 0 and not clean_text(v["repair_reason"]):
                st.caption("Reason is required when Repairs & Maintenance has an amount.")
        revenue, transporter_freight = trip_freight(v)
        if own_workflow and number(v.get("unloading_charges")):
            revenue_target.caption(f"Revenue freight including unloading {format_inr(revenue)}")
        if current_user == "Vijay":
            finance = vijay_finance_summary(
                revenue, v["upi"], v["diesel_advance"], v["cash_advance"],
                v["rtgs_advance"], v["toll_expense"], v["billtee"],
            )
            total, total_advance, balance = (
                finance["total_expense"], finance["total_advance"], finance["profit_loss"],
            )
        elif own_workflow:
            total = sum(number(v[field]) for field in PAYMENT_FIELDS.values()) + number(v["toll_expense"]) + number(v["repairs_maintenance"])
            total_advance = total
            if current_user in {'Ajit', 'Manish'}:
                total += number(v.get('halting_charges')) + number(v.get('loading_charges'))
            balance = number(revenue) - total
        else:
            payment = advance_summary(transporter_freight, *(v[f] for f in PAYMENT_FIELDS.values()), v["billtee"])
            total, balance = float(payment["total_advance"]), float(payment["balance_payable"])
            total_advance = total
        if sid_preview:
            if current_user == 'Ajit':
                totals_panel = st.container(key='ajit_payment_totals')
                remark_panel, save_panel = st.container(key='ajit_payment_footer').columns([3, 1], vertical_alignment='bottom')
            else:
                remark_panel, totals_panel, save_panel = st.columns([3, 3, 1.8], vertical_alignment="center")
            if layout_targets is not None:
                layout_targets['save'] = save_panel
        if current_user in {'Ajit', 'Manish'}:
            summary = totals_panel.columns(2 if own_workflow else 4)
            if own_workflow:
                summary[0].metric("Total expense", format_inr(total))
                loss_class = " negative" if balance < 0 else ""
                summary[1].markdown(f'<div class="profit-loss-card{loss_class}"><span>Profit / Loss</span><strong>{format_inr(balance)}</strong></div>', unsafe_allow_html=True)
            else:
                trip_expense = transporter_freight + number(v.get('halting_charges')) + number(v.get('loading_charges'))
                summary[0].metric("Total advance", format_inr(total_advance))
                summary[1].metric("Balance payable", format_inr(balance))
                summary[2].metric("Total Expense", format_inr(trip_expense))
                summary[3].metric("Profit / Loss", format_inr(number(revenue) - trip_expense))
        else:
            summary = (totals_panel if sid_preview else st).columns(3 if current_user == "Vijay" or not own_workflow else 2)
            metric_offset = 0
            if not own_workflow:
                summary[0].metric("Transporter freight", format_inr(transporter_freight))
                metric_offset = 1
            if current_user == "Vijay":
                summary[0].metric("Total Expense", format_inr(total))
                summary[1].metric("Total Advance", format_inr(total_advance))
                loss_class = " negative" if balance < 0 else ""
                summary[2].markdown(f'<div class="profit-loss-card{loss_class}"><span>Profit / Loss</span><strong>{format_inr(balance)}</strong></div>', unsafe_allow_html=True)
            else:
                summary[metric_offset].metric("Total expense" if own_workflow else "Total advance", format_inr(total))
            if own_workflow and current_user != "Vijay":
                loss_class = " negative" if balance < 0 else ""
                summary[metric_offset + 1].markdown(f'<div class="profit-loss-card{loss_class}"><span>Profit / Loss</span><strong>{format_inr(balance)}</strong></div>', unsafe_allow_html=True)
            elif not own_workflow:
                summary[metric_offset + 1].metric("Balance payable", format_inr(balance), help="Transporter freight minus RTGS, Cash, UPI, Diesel and Billtee deductions. A negative amount indicates an overpayment.")
        if balance < 0 and not own_workflow:
            st.warning(f"Advance exceeds transporter freight by {format_inr(abs(balance))}. Please review the payment amounts.")
        remark_key = f"{prefix}_remarks"
        generated_remark = trip_auto_remark(v["vehicle_number"], v["from_location"], v["to_location"], v["vehicle_capacity"], v["date"])
        if any(clean_text(v[field]) for field in ("vehicle_number", "from_location", "to_location", "vehicle_capacity")):
            sync_auto_remark(remark_key, generated_remark)
        v["remarks"] = (remark_panel if sid_preview else st).text_area("Remarks", key=remark_key, placeholder="Auto-filled from the trip details")
        v.setdefault('diesel_quantity', number(st.session_state.get(f'{prefix}_diesel_quantity')))
        v.setdefault('diesel_rate', number(st.session_state.get(f'{prefix}_diesel_rate')))
    return v


components.html(action_button_feedback_script(), height=0, scrolling=False)
require_authentication()
# Sid has no entry forms to recover. A browser-component handshake must not
# block his dashboard/reports (including after a reconnect or browser update).
if st.session_state['authenticated_user'] != 'Sid':
    entry_draft_bridge(st.session_state['authenticated_user'])
render_mobile_resume_styles()
if st.session_state.pop("welcome_pending", False):
    member = st.session_state["authenticated_user"]
    display_name = "Sid Pillai" if member == "Sid" else member
    st.toast(f"Welcome {display_name}!", icon="👋")

current_user = st.session_state.get("authenticated_user", "Unknown member")
try:
    store, snapshot, CUSTOM_COMPANIES = load_database_snapshot(
        get_store, secret("DATABASE_URL"), STORE_INTERFACE_VERSION,
        include_payments=current_user in BALANCE_PAYMENT_USERS or current_user in SPECIAL_MEMBERS,
        include_logs=current_user in SPECIAL_MEMBERS,
    )
except Exception as exc:
    log_database_startup_failure(exc)
    st.error('Oneshot could not connect to the database. Please try again shortly.')
    st.button('Retry connection', key='retry_database_connection')
    st.stop()

if current_user == 'Shyam':
    st.markdown('''<style>
    .stApp *, [data-testid="stDialog"] *{scrollbar-width:auto;scrollbar-color:#8b949e #e8edf2}
    .stApp ::-webkit-scrollbar,[data-testid="stDialog"] ::-webkit-scrollbar{width:18px;height:18px}
    .stApp ::-webkit-scrollbar-track,[data-testid="stDialog"] ::-webkit-scrollbar-track{background:#e8edf2;border-radius:9px}
    .stApp ::-webkit-scrollbar-thumb,[data-testid="stDialog"] ::-webkit-scrollbar-thumb{background:#8b949e;border:3px solid #e8edf2;border-radius:9px;min-height:42px}
    .stApp ::-webkit-scrollbar-thumb:hover,[data-testid="stDialog"] ::-webkit-scrollbar-thumb:hover{background:#596673}
    [data-testid="stDialog"] [role="dialog"]{width:min(1400px,96vw);max-width:96vw}
    </style>''', unsafe_allow_html=True)
if current_user == 'Sid' and store.legacy_year_repair.get('skipped'):
    st.warning('These older dates need manual review and were not changed: ' + ', '.join(store.legacy_year_repair['skipped']))
normalization_rows, balance_requests, upi_requests, dashboard_logs = snapshot
normalization_rows = project_vijay_records(normalization_rows)
st.session_state.pop("_saved_lr_receipts", None)
if not st.session_state.get('_records_edit_request_number'):
    st.session_state.pop('_records_edited_rows', None)
historical_business_memory = (
    {} if current_user in {"Sid", "Vinod", "Nikhat"}
    else cached_business_memory(normalization_rows, profile_revision=4)
)
business_memory = historical_business_memory
if current_user == "Ashok":
    new_ashok_profile_rows = [
        row for row in normalization_rows
        if clean_text(row.get("created_by")) == "Ashok"
        and unpack(row.get("dtr_data")).get("_beneficiary_profile_version") == 2
    ]
    new_ashok_memory = cached_business_memory(new_ashok_profile_rows, profile_revision=4)
    business_memory = {
        **historical_business_memory,
        "beneficiaries": new_ashok_memory["beneficiaries"],
        "transporters": new_ashok_memory["transporters"],
        "transporter_beneficiaries": new_ashok_memory["transporter_beneficiaries"],
    }
KNOWN_COMPANIES = [name for name in company_choices(normalization_rows, CUSTOM_COMPANIES) if name and name != ADD_NEW]
KNOWN_DRIVERS = sorted({clean_text(unpack(row.get('dtr_data')).get('Driver Name'))
                        for row in normalization_rows} - {''}, key=str.casefold)
KNOWN_LOCATIONS = sorted({
    clean_text(row.get(field))
    for row in normalization_rows for field in ("from_location", "to_location")
} - {""}, key=str.casefold)
is_special_member = current_user in SPECIAL_MEMBERS
can_use_direct_expenses = is_special_member or current_user == "Manish"
can_generate_reports = is_special_member or current_user == "Ashok"
can_generate_pnl = current_user in PNL_MEMBERS
record_branch_scope = LIMITED_RECORD_BRANCH.get(current_user)
allowed_entry_branches = [record_branch_scope] if record_branch_scope else BRANCHES
if st.session_state.pop("reset_trip_form", False):
    clear_entry_state(st.session_state)
saved_entry_notice = st.session_state.pop("saved_entry_notice", None)
st.session_state.pop("_expense_snapshot_dirty", None)


def audit_action(action, request_number="", details=""):
    if 'report' in action.lower():
        details = json.dumps({'message': details, 'report': {
            'Report type': action.removeprefix('Downloaded ').removesuffix(' report'),
            'Date range': details, 'Branch': record_branch_scope or 'All',
            'Generated by': current_user,
            'Vehicle': st.session_state.get('pnl_vehicle_filter', 'All') if 'P&L' in action else 'All',
            'Ownership': st.session_state.get('pnl_ownership_filter', 'Both') if 'P&L' in action else 'Both',
        }})
    store.log_action(current_user, action, request_number, details)


def soft_delete_record(record, details=""):
    """Hide a record while retaining its data and revision history for recovery."""
    data = unpack(record.get("dtr_data"))
    data["_deleted_previous_status"] = clean_text(record.get("status")) or "Submitted"
    store.update(
        record["request_number"],
        {"status": "Cancelled", "is_archived": True, "dtr_data": data},
        "records_soft_delete", current_user,
    )
    store.log_action(current_user, "Deleted record", record["request_number"], details or request_label(record))
    return True


@st.dialog("Delete record?", on_dismiss="rerun")
def confirm_record_delete(record):
    st.warning(f"Delete {request_label(record)}? The record will be hidden, but retained for recovery.")
    cancel_column, delete_column = st.columns(2)
    if cancel_column.button("Cancel", use_container_width=True, key=f"cancel_delete_{record['request_number']}"):
        components.html(saved_record_script('delete-cancel'), height=0, scrolling=False)
        return
    if delete_column.button(
        "Confirm delete", type="primary", use_container_width=True,
        key=f"confirm_delete_{record['request_number']}",
    ):
        soft_delete_record(record)
        st.toast(f"Deleted {request_label(record)}.", icon="🗑️", duration=5)
        st.success(f"Deleted {request_label(record)}.")
        components.html(saved_record_script('delete-success'), height=0, scrolling=False)
        return


def complete_rtgs_download(request_numbers, start, end):
    updated = store.mark_rtgs_done(request_numbers, edited_by=current_user)
    st.session_state['_report_refresh_source'] = True
    audit_action(
        "Downloaded RTGS report", "",
        f"{start:%d/%m/%Y} to {end:%d/%m/%Y} · {updated} record(s)",
    )


@st.dialog("Edit record and view invoice", width="large", dismissible=True, on_dismiss="ignore")
def view_record(row):
    st.markdown('''<style>
    [data-testid="stDialog"] [role="dialog"]{position:relative;width:min(1400px,96vw);max-width:96vw;max-height:calc(100dvh - 80px);overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;scrollbar-gutter:stable;scrollbar-width:auto;scrollbar-color:#8b949e #e8edf2}
    [data-testid="stDialog"] [role="dialog"]::-webkit-scrollbar{width:18px;height:18px}
    [data-testid="stDialog"] [role="dialog"]::-webkit-scrollbar-track{background:#e8edf2;border-radius:9px}
    [data-testid="stDialog"] [role="dialog"]::-webkit-scrollbar-thumb{background:#8b949e;border:3px solid #e8edf2;border-radius:9px;min-height:42px}
    </style>''', unsafe_allow_html=True)
    components.html(explicit_close_script(), height=0, scrolling=False)
    if not can_view_record(current_user, row):
        st.error("You are not authorized to view this record.")
        return
    legacy_own_expense = (
        row.get("report_scope") == "Expense"
        and clean_text(row.get("created_by")) == current_user
        and not clean_text(row.get("branch"))
    )
    if record_branch_scope and canonical_branch(row.get("branch")).casefold() != canonical_branch(record_branch_scope).casefold() and not (legacy_own_expense or (current_user == "Vijay" and is_vijay_workbook_record(row))):
        st.error("You are not authorized to view this record.")
        return
    request_number = row["request_number"]
    raw, is_expense = unpack(row.get("dtr_data")), row.get("report_scope") == "Expense"
    is_manish_expense = clean_text(row.get("created_by")) == "Manish" and is_expense
    is_imported = is_vijay_workbook_record(row)
    is_vijay_record = clean_text(row.get("created_by")) == "Vijay" and not is_expense
    is_own_record = is_own_vehicle(row.get("ownership_type")) and not is_expense
    rtgs_raw = unpack(row.get("rtgs_data"))
    display = {
        "Date": row.get("trip_date"), "Type": "Direct expense" if is_expense else "Trip",
        "Branch": row.get("branch", ""), "Company": row.get("company_name", ""),
        "Customer Name": raw.get("Customer Name", ""),
        "Vehicle": row.get("vehicle_number", ""), "Vehicle Capacity": row.get("vehicle_type", ""),
        "Driver Name": raw.get('Driver Name', ''),
        "Own / Outside": row.get("ownership_type", ""), "From": row.get("from_location", ""),
        "To": row.get("to_location", ""), "LR No.": raw.get("LR No.", ""),
        "Invoice No.": raw.get("Invoice No.") or row.get("invoice_number", ""),
        "Beneficiary": row.get("beneficiary_name", ""), "Account Number": rtgs_raw.get("BENE_ACC_NO", ""),
        "IFSC": rtgs_raw.get("BENE_IFSC", ""),
        "Transporter Name": canonical_transporter_name(row.get("transporter_name"), row.get("created_by")),
        "Vehicle Placed By": canonical_vehicle_placer(raw.get("Veh Placed by")),
        "Revenue": number(row.get("revenue")), "Transporter Freight": number(row.get("transporter_freight")),
        "RTGS": number(row.get("rtgs_advance")), "Cash": number(row.get("cash_advance")),
        "UPI": number(row.get("upi")), "Diesel": number(row.get("diesel_advance")),
        "Add Pumps": raw.get("Diesel Pump Name", ""), "Card Name": raw.get("Card Name", ""),
        "Billtee": number(raw.get("Billtee")), "Remarks": row.get("notes", ""),
    }
    if not is_expense:
        display.update({
            "Diesel Qty": number(row.get("diesel_quantity")),
            "Diesel Rate": number(raw.get("Diesel Rate")),
        })
    if is_expense:
        display.update(raw.get("categories", {}))
        display.setdefault("Unloading charges", 0.0)
        stored_periods = expense_periods(row)
        for category in PERIOD_EXPENSE_CATEGORIES:
            period = normalize_period(stored_periods.get(category))
            if period:
                display[f"{category} Period Start"] = period[0]
                display[f"{category} Period End"] = period[1]
        if is_manish_expense:
            display.update({
                "Card": number(raw.get("payments", {}).get("Card")),
                "Cardholders Name": raw.get("Cardholders Name", ""),
            })
    if is_own_record:
        display.update({
            "Toll Expense": number(raw.get("Toll Expense")),
            "Profit / Loss": number(row.get("balance_amount")),
        })
        if "Unloading Expense" in raw:
            display["Unloading Expense"] = number(raw["Unloading Expense"])
        if not is_vijay_record or (is_imported and not raw.get("_vijay_trip_upload")):
            if not is_vijay_record:
                display.pop("Billtee", None)
            display.update({
                "Repairs & Maintenance": number(raw.get("Repairs & Maintenance")),
                "Reason": raw.get("Repair Reason", ""),
            })
    if is_vijay_record:
        display.update({'Case':number(raw.get('Case')), 'Jar':number(raw.get('Jar'))})
    editable = can_edit_record(current_user, row)
    locked_columns = (["Type", "Branch"] if record_branch_scope else ["Type"]) if editable else list(display)
    if row.get('company_name') == 'Empty Vehicle':
        locked_columns.append('Company')
    if is_own_record:
        locked_columns.append("Profit / Loss")
    if raw.get("_lr_match_extra"):
        render_additional_lr_invoices(request_number)
    def load_record_evidence():
        try:
            return lazy_evidence(row, store.get_evidence(request_number))
        except ArchiveError:
            st.warning("Archived invoice could not be loaded. Try again or attach the original invoice in this record.")
            return None
    if document_id := raw.get(VIJAY_DOCUMENT_ID):
        st.caption(f"Document ID · {document_id}")
    if needs_attention(row, raw):
        st.warning("Needs Attention — " + raw.get(LINK_REASON, "Invoice evidence is missing."))
    edited_item, replacement_evidence, save_clicked = record_form(
        display, {}, request_number, locked_columns, BRANCHES,
        load_evidence=load_record_evidence, can_edit=editable,
        companies=company_choices(normalization_rows, CUSTOM_COMPANIES), drivers=KNOWN_DRIVERS,
        review_company=is_unresolved_saint_gobain(row))
    replace_evidence_key = f"replace_record_evidence_{request_number}"
    repair_reason_missing = is_own_record and number(edited_item.get("Repairs & Maintenance")) > 0 and not is_imported and not clean_text(edited_item.get("Reason"))
    if repair_reason_missing:
        st.caption("Reason is required before repair and maintenance changes can be saved.")
    edited_trip_date = parse_dtr_date(edited_item.get('Date'))
    invalid_ashok_date = edited_trip_date is None or edited_trip_date < OPERATIONS_START
    if invalid_ashok_date:
        st.error("Enter a valid date in 2026 or later. Previous months are allowed.")
    missing_unloading_vehicle = (
        is_expense and number(edited_item.get("Unloading charges")) > 0
        and not canonical_vehicle_number(edited_item.get("Vehicle"))
    )
    if missing_unloading_vehicle:
        st.error("Enter a vehicle number for Unloading charges.")
    if save_clicked and editable and not (repair_reason_missing or invalid_ashok_date or missing_unloading_vehicle):
        item = edited_item
        if is_vijay_record:
            item['LR No.'], item['Invoice No.'] = reconcile_vijay_identifiers(
                raw.get('LR No.'), row.get('invoice_number') or raw.get('Invoice No.'),
                item.get('LR No.'), item.get('Invoice No.'),
            )
        ownership_type = clean_text(item["Own / Outside"])
        transporter_freight = float(applicable_transporter_freight(ownership_type, item["Transporter Freight"]))
        billtee = number(item.get("Billtee"))
        repairs_maintenance = number(item.get("Repairs & Maintenance"))
        toll_expense = number(item.get("Toll Expense"))
        unloading_expense = number(item.get("Unloading Expense"))
        update_values = {
            "trip_date": edited_trip_date, "branch": clean_text(item["Branch"]),
            "company_name": clean_text(item['Company']) if item.get('_custom_company_name') else canonical_company(item["Company"], KNOWN_COMPANIES), "vehicle_number": canonical_vehicle_number(item["Vehicle"]),
            "vehicle_type": canonical_vehicle_capacity(item["Vehicle Capacity"]), "ownership_type": ownership_type,
            "from_location": canonical_location(item["From"], KNOWN_LOCATIONS), "to_location": canonical_location(item["To"], KNOWN_LOCATIONS),
            "invoice_number": clean_text(item["Invoice No."]), "beneficiary_name": clean_text(item["Beneficiary"]),
            "transporter_name": canonical_transporter_name(item["Transporter Name"], row.get("created_by")),
            "revenue": number(item["Revenue"]), "transporter_freight": transporter_freight,
            "rtgs_advance": number(item["RTGS"]), "cash_advance": number(item["Cash"]),
            "upi": number(item["UPI"]), "diesel_quantity": number(item.get("Diesel Qty")) or None,
            "diesel_advance": number(item["Diesel"]),
            "notes": trip_auto_remark(item["Vehicle"], item["From"], item["To"], item["Vehicle Capacity"], as_date(item["Date"])) if not is_expense else plain_remark(item["Remarks"]),
        }
        if replacement_evidence is not None:
            update_values.update({
                "source_filename": replacement_evidence.name,
                "source_mime_type": replacement_evidence.type or "application/octet-stream",
                "source_image": replacement_evidence.getvalue(),
            })
            if VIJAY_DOCUMENT_ID in raw:
                raw = {**raw, VIJAY_DOCUMENT_ID: source_document_id(update_values["source_image"])}
        if is_expense:
            categories = {name: number(item.get(name)) for name in ALL_DIRECT_EXPENSE_COLUMNS}
            periods = dict(raw.get("periods", {}))
            for category in PERIOD_EXPENSE_CATEGORIES:
                start_key, end_key = f"{category} Period Start", f"{category} Period End"
                if start_key in item and end_key in item and number(item.get(category)):
                    periods[category] = serialize_period((item[start_key], item[end_key]))
                elif not number(item.get(category)):
                    periods.pop(category, None)
            card = number(item.get("Card")) if is_manish_expense else number(raw.get("payments", {}).get("Card"))
            payments = {
                "UPI": number(item["UPI"]), "Diesel": number(item["Diesel"]),
                "Cash": number(item["Cash"]), "RTGS": number(item["RTGS"]), "Card": card,
            }
            update_values.update({
                "amount": sum(categories.values()),
                "expense_type": ', '.join(name for name, value in categories.items() if value),
                "payment_mode": ", ".join(name for name, value in payments.items() if value),
                "total_advance": sum(payments.values()),
                "dtr_data": {
                    **raw, "categories": categories, "payments": payments, "periods": periods,
                    "Diesel Pump Name": clean_text(item["Add Pumps"]), "Card Name": clean_text(item["Card Name"]),
                    "Cardholders Name": clean_text(item.get("Cardholders Name")),
                },
                "rtgs_data": {
                    **rtgs_raw, "BENE_ACC_NO": clean_text(item["Account Number"]),
                    "BENE_IFSC": clean_text(item["IFSC"]),
                },
            })
        else:
            if is_vijay_record:
                finance = vijay_finance_summary(
                    item["Revenue"], item["UPI"], item["Diesel"], item["Cash"], item["RTGS"],
                    toll_expense + unloading_expense + (repairs_maintenance if is_imported else 0), billtee,
                )
                total, total_advance, balance = (
                    finance["total_expense"], finance["total_advance"], finance["profit_loss"],
                )
            elif is_own_record:
                total = sum(number(item[name]) for name in ("RTGS", "Cash", "UPI", "Diesel")) + toll_expense + repairs_maintenance
                total_advance = total
                if row.get('created_by') == 'Ajit':
                    total += number(raw.get('Halting Charges')) + number(raw.get('Loading Charges'))
                balance = number(item["Revenue"]) - total
            else:
                payment = advance_summary(transporter_freight, *(item[name] for name in ("RTGS", "Cash", "UPI", "Diesel")), billtee)
                total, balance = float(payment["total_advance"]), float(payment["balance_payable"])
                total_advance = total
            normalized_company = clean_text(item['Company']) if item.get('_custom_company_name') else canonical_company(item["Company"], KNOWN_COMPANIES)
            normalized_from = canonical_location(item["From"], KNOWN_LOCATIONS)
            normalized_to = canonical_location(item["To"], KNOWN_LOCATIONS)
            normalized_capacity = canonical_vehicle_capacity(item["Vehicle Capacity"])
            normalized_vehicle = canonical_vehicle_number(item["Vehicle"])
            normalized_remark = trip_auto_remark(normalized_vehicle, normalized_from, normalized_to, normalized_capacity, update_values["trip_date"])
            if is_imported and row.get("notes"):
                normalized_remark = row["notes"]
            update_values["notes"] = normalized_remark
            updated_dtr = {
                **raw, "Branch": item["Branch"], "Compnay Name": normalized_company, "Date": update_values["trip_date"],
                "Customer Name": clean_text(item.get("Customer Name", raw.get("Customer Name", ""))),
                'Driver Name':clean_text(item.get('Driver Name')),
                "Vehicle No.": normalized_vehicle, "Vehicle Type": normalized_capacity,
                "Own/Outside Veh.": item["Own / Outside"], "From": normalized_from, "To": normalized_to,
                "LR No.": item["LR No."], "Invoice No.": item["Invoice No."], "Revenue": item["Revenue"],
                "Transporter Freight": transporter_freight, "RTGS ADVANCE": item["RTGS"], "Cash Adv.": item["Cash"],
                "UPI": item["UPI"], "Diesel Adv.": item["Diesel"], "Diesel Pump Name": clean_text(item["Add Pumps"]),
                "Card Name": clean_text(item["Card Name"]), "Billtee": billtee, "Total Adv.": total_advance,
                "Balance Amt.": balance, "Toll Expense": toll_expense, "Repairs & Maintenance": repairs_maintenance,
                "Repair Reason": clean_text(item.get("Reason")), "Benificiary Name": item["Beneficiary"],
                "Transporter Name": canonical_transporter_name(item["Transporter Name"], row.get("created_by")),
                "Diesel Qty": number(item.get("Diesel Qty")), "Diesel Rate": number(item.get("Diesel Rate")),
                "Veh Placed by": canonical_vehicle_placer(item["Vehicle Placed By"]), "Remark": normalized_remark,
            }
            if item.get('_custom_company_name'):
                updated_dtr['_custom_company_name'] = True
            if current_user == "Ashok" and clean_text(row.get("created_by")) == "Ashok":
                updated_dtr["_beneficiary_profile_version"] = 2
            if "Unloading Expense" in raw:
                updated_dtr["Unloading Expense"] = unloading_expense
            if is_vijay_record:
                updated_dtr.update({'Case':number(item.get('Case')), 'Jar':number(item.get('Jar'))})
            updated_rtgs = {
                **rtgs_raw, "BNF_NAME": item["Beneficiary"], "BENE_ACC_NO": item["Account Number"],
                "BENE_IFSC": item["IFSC"], "AMOUNT": item["RTGS"], "REMARK": normalized_remark,
                "Origin Area": item["Branch"],
            }
            update_values.update({
                "amount": total, "total_advance": total_advance, "balance_amount": balance,
                "payment_mode": ", ".join(
                    [
                        *(name for name in ("RTGS", "Cash", "UPI", "Diesel") if number(item.get(name))),
                        *(["Toll Expense"] if toll_expense else []),
                        *(["Unloading Expense"] if unloading_expense else []),
                        *(["Billtee"] if billtee else []),
                    ]
                ),
                "dtr_data": updated_dtr, "rtgs_data": updated_rtgs,
            })
        with st.spinner('Saving record changes…'):
            try:
                store.update(row["request_number"], update_values, "records_tab", current_user,
                             expected_version=row.get('updated_at'))
            except ValueError as exc:
                st.error(str(exc))
                return
        st.session_state.pop(replace_evidence_key, None)
        st.session_state.pop("evidence_request_number", None)
        st.session_state.pop("evidence_record", None)
        st.session_state['_records_edit_request_number'] = row['request_number']
        st.session_state['_records_edit_notice'] = 'Edits have been made'
        components.html(close_edited_record_script(), height=0, scrolling=False)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap');
.stToast{background:#dcfce7!important;color:#14532d!important;border:1px solid #73d69b!important;filter:none!important;box-shadow:0 10px 30px #14532d26!important}
.stToast [data-testid="stMarkdownContainer"] p{color:#14532d!important;font-weight:700!important}
:root{color-scheme:light;--ink:#1d1d1f;--muted:#6e6e73;--teal:#0071e3;--teal2:#2997ff;--navy:#061b33;--line:#dfe5ec;--paper:#fff;--voice:#20a464}
@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
@keyframes breathe{0%,100%{box-shadow:0 0 0 0 rgba(18,165,148,.24)}50%{box-shadow:0 0 0 7px rgba(18,165,148,0)}}
@keyframes sheen{from{transform:translateX(-130%)}to{transform:translateX(180%)}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}}
html,body,[class*="css"]{font-family:'DM Sans',sans-serif}.stApp,[data-testid="stAppViewContainer"]{color:var(--ink);background:radial-gradient(circle at 8% 0%,rgba(41,151,255,.13),transparent 25rem),radial-gradient(circle at 94% 10%,rgba(100,80,255,.08),transparent 28rem),#f5f5f7}
[data-testid="stHeader"]{background:rgba(245,245,247,.78);backdrop-filter:blur(16px)}.block-container{max-width:1200px;padding:5.25rem 2rem 5rem}.app-hero{position:relative;overflow:hidden;display:flex;align-items:center;justify-content:space-between;padding:22px 25px;margin-bottom:22px;color:#fff;background:linear-gradient(125deg,#061b33 0%,#064a91 52%,#0071e3 100%);border:1px solid rgba(255,255,255,.15);border-radius:24px;box-shadow:0 18px 50px rgba(0,75,155,.2);animation:rise .45s ease-out}.app-hero:after{content:"";position:absolute;inset:-70% auto -70% -30%;width:28%;background:linear-gradient(90deg,transparent,rgba(255,255,255,.12),transparent);transform:rotate(14deg);animation:sheen 7s ease-in-out infinite}.brand-row{display:flex;align-items:center;gap:14px}.brand-mark{display:grid;place-items:center;width:46px;height:46px;border-radius:14px;background:linear-gradient(145deg,#cbe8ff,#fff);color:#0062c7;font:800 1.25rem 'Manrope';box-shadow:inset 0 0 0 1px rgba(255,255,255,.5)}.brand{font:800 clamp(1.6rem,3vw,2.2rem) 'Manrope';letter-spacing:-.045em}.brand span{color:#7bc4ff}.subtitle{margin-top:3px;color:#d7eaff;font-size:.92rem}.status-pill{display:flex;align-items:center;gap:8px;padding:8px 12px;border:1px solid rgba(255,255,255,.2);border-radius:999px;background:rgba(255,255,255,.12);font-size:.78rem;font-weight:700;white-space:nowrap}.status-dot{width:8px;height:8px;border-radius:50%;background:#56efb5;animation:breathe 2.4s infinite}
.stTabs [data-baseweb="tab-list"]{position:relative;isolation:isolate;width:fit-content;max-width:100%;gap:5px;padding:7px;margin:0 0 3px;overflow-x:auto;border:1px solid rgba(255,255,255,.78);border-radius:999px;background:rgba(255,255,255,.3);box-shadow:inset 0 1px 0 rgba(255,255,255,.9),inset 0 -1px 0 rgba(80,80,90,.08),0 10px 30px rgba(40,45,55,.08);backdrop-filter:blur(24px) saturate(150%);-webkit-backdrop-filter:blur(24px) saturate(150%)}.stTabs [data-baseweb="tab-list"]:before{content:"";position:absolute;z-index:-1;inset:1px;border-radius:inherit;background:linear-gradient(115deg,rgba(255,255,255,.42),transparent 45%,rgba(255,255,255,.18));pointer-events:none}[data-testid="stTabs"] [data-testid="stTab"]{position:relative;height:45px;overflow:hidden;border:1px solid transparent;border-radius:999px;background-clip:padding-box;padding:9px 21px;color:#30343b;font-family:-apple-system,BlinkMacSystemFont,'SF Pro Display','DM Sans',sans-serif;font-size:.9rem;font-weight:600;letter-spacing:-.01em;white-space:nowrap;transition:color .22s ease,background .22s ease,box-shadow .22s ease,transform .22s ease}[data-testid="stTabs"] [data-testid="stTab"]:hover{color:#1d1d1f;background:#edf8fd;border-color:rgba(190,224,240,.82);border-radius:999px;box-shadow:inset 0 1px 0 rgba(255,255,255,.9),0 4px 12px rgba(77,145,175,.1);transform:translateY(-1px)}[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"]{color:#1d1d1f!important;border-color:rgba(255,255,255,.86)!important;background:rgba(255,255,255,.62)!important;box-shadow:inset 0 1px 0 rgba(255,255,255,.98),inset 0 -1px 0 rgba(70,70,80,.08),0 5px 14px rgba(35,40,50,.11)!important;text-shadow:none;transform:translateY(-1px)}[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"]:after{content:"";position:absolute;inset:2px 8px auto;height:40%;border-radius:999px;background:linear-gradient(180deg,rgba(255,255,255,.42),rgba(255,255,255,0));pointer-events:none}.stTabs [data-baseweb="tab-highlight"]{display:none}.stTabs [data-baseweb="tab-panel"]{animation:rise .36s ease-out}
[data-testid="stTabs"] [data-testid="stTab"]{overflow:hidden!important;border-radius:999px!important}[data-testid="stTabs"] [data-testid="stTab"]:hover{background:#edf8fd!important;border-color:rgba(190,224,240,.82)!important;border-radius:999px!important}
/* Hide only the indicator, never the selected tab's Markdown label. */
[data-testid="stTabs"] [data-testid="stTab"][aria-selected] > div[data-testid="stMarkdownContainer"]{display:block!important}
[data-testid="stTabs"] [data-baseweb="tab-highlight"]{display:none!important}
/* Compact uploader layout across Streamlit versions; retain the native file input. */
[data-testid="stFileUploaderDropzone"]{display:flex;gap:14px;justify-content:flex-start;padding:12px 14px}
[data-testid="stFileUploaderDropzoneInstructions"]{order:2;min-width:0}
[data-testid="stFileUploaderDropzoneInstructions"]>span{display:none}
[data-testid="stFileUploaderDropzoneInstructions"]>div>span:first-child{display:none}
[data-testid="stFileUploaderDropzone"]>span{order:1;flex-shrink:0}
[data-testid="stFileUploaderDropzone"]>span button{font-size:0}
[data-testid="stFileUploaderDropzone"]>span button:after{content:"Upload";font-size:14px}
[class*="st-key-trip_"][class*="_voice_autofill"] button,[class*="st-key-expense_"][class*="_voice_autofill"] button{color:#fff!important;background:linear-gradient(135deg,#1f9d60,#27b974)!important;box-shadow:0 8px 20px rgba(31,157,96,.22)!important}
[class*="st-key-trip_"][class*="_voice_autofill"] button:disabled,[class*="st-key-expense_"][class*="_voice_autofill"] button:disabled{background:#8fd5ae!important;opacity:.72!important}
[data-testid="stTabs"] [role="tablist"]{padding-bottom:8px!important}
.page-intro{display:flex;gap:14px;align-items:center;margin:26px 0 18px}.page-icon{display:grid;place-items:center;width:48px;height:48px;border-radius:15px;background:linear-gradient(145deg,#e1f7f2,#f5fffd);border:1px solid #cbe9e3;font-size:1.35rem;box-shadow:0 8px 22px rgba(8,127,115,.09)}.eyebrow{color:var(--teal);font-size:.7rem;font-weight:800;letter-spacing:.12em;text-transform:uppercase}.page-intro h2{font:800 1.45rem 'Manrope';letter-spacing:-.025em;margin:2px 0}.page-intro p{margin:0;color:var(--muted);font-size:.9rem}.flow-strip{display:flex;gap:8px;margin:0 0 18px}.flow-step{display:flex;align-items:center;gap:7px;padding:8px 12px;border:1px solid var(--line);border-radius:999px;background:rgba(255,255,255,.75);color:#7b898d;font-size:.76rem;font-weight:700}.flow-step span{display:grid;place-items:center;width:20px;height:20px;border-radius:50%;background:#eaf1ef;color:#647572;font-size:.68rem}.flow-step.active{border-color:#b8e2da;background:#e8f7f4;color:#087468}.flow-step.active span{color:#fff;background:var(--teal)}.memory-card{margin:9px 0 5px;padding:12px 14px;border:1px solid #cae6df;border-radius:13px;background:linear-gradient(135deg,#f3fbf9,#f8f9ff);box-shadow:0 6px 18px rgba(8,127,115,.06)}.memory-card small{display:block;color:#087f73;font-size:.62rem;font-weight:800;letter-spacing:.1em}.memory-card strong{display:block;margin:2px 0;color:#24444a;font-size:.83rem}.memory-card p{display:flex;flex-wrap:wrap;gap:6px;margin:5px 0 0}.memory-card span{padding:4px 7px;border-radius:7px;background:#fff;border:1px solid #e1ece9;color:#60716f;font-size:.72rem}.memory-card span b{color:#1d514b;margin-right:3px}
.billtee-board{width:100%;margin:6px 0 18px;border-collapse:separate;border-spacing:0;overflow:hidden;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.82)}.billtee-board th,.billtee-board td{padding:11px 15px;text-align:left;border-bottom:1px solid #edf1f5;font-weight:800}.billtee-board th{color:var(--muted);font-size:.75rem;text-transform:uppercase;letter-spacing:.05em}.billtee-board td:last-child,.billtee-board th:last-child{text-align:right}.billtee-board tr:last-child td{border-bottom:0}
div[data-testid="stVerticalBlockBorderWrapper"]{background:rgba(255,255,255,.92);border:1px solid rgba(215,228,224,.95)!important;border-radius:20px;box-shadow:0 12px 36px rgba(34,63,68,.075);transition:transform .2s ease,box-shadow .2s ease}div[data-testid="stVerticalBlockBorderWrapper"]:hover{box-shadow:0 16px 42px rgba(34,63,68,.1)}h4{font:800 1rem 'Manrope'!important;color:#214047!important;padding:10px 0 7px!important;border-bottom:1px solid #edf2f1}
[data-testid="stFileUploader"]{padding:13px;border-radius:17px;background:rgba(255,255,255,.78);border:1px solid var(--line)}[data-testid="stFileUploaderDropzone"]{border:1.5px dashed #8bbdec;background:linear-gradient(145deg,#f7fbff,#edf6ff);border-radius:13px;transition:all .2s ease}[data-testid="stFileUploaderDropzone"]:hover{border-color:var(--teal);transform:translateY(-1px);box-shadow:0 8px 20px rgba(0,113,227,.1)}[data-testid="stAudioInput"]{padding:13px;border:1px solid var(--line);border-radius:17px;background:rgba(255,255,255,.78)}[data-testid="stAudioInput"] button{color:#fff!important;background:#0071e3!important;border:2px solid #0071e3!important;border-radius:999px!important;box-shadow:0 3px 10px rgba(0,113,227,.25)!important}
[data-baseweb="input"]>div,[data-baseweb="select"]>div,textarea{border-color:#dce3eb!important;border-radius:12px!important;background:#fff!important;transition:border .18s ease,box-shadow .18s ease!important}[data-baseweb="input"]>div:focus-within,[data-baseweb="select"]>div:focus-within,textarea:focus{border-color:#0071e3!important;box-shadow:0 0 0 3px rgba(0,113,227,.1)!important}[data-testid="InputInstructions"]{display:none!important}[data-testid="stNumberInput"] button{display:none!important}.stButton>button,.stDownloadButton>button{border-radius:999px;font-weight:700;min-height:42px;padding-left:20px;padding-right:20px;transition:transform .18s ease,box-shadow .18s ease}.stButton>button[kind="primary"],.stDownloadButton>button[kind="primary"]{position:relative;overflow:hidden;border:0;color:#fff;background:#0071e3;box-shadow:0 7px 18px rgba(0,113,227,.22)}.stButton>button:hover,.stDownloadButton>button:hover{transform:translateY(-1px);box-shadow:0 10px 24px rgba(0,113,227,.28)}[class*="st-key-delete_record_"] button,[class*="st-key-remove_record_evidence_"] button{min-width:46px!important;padding:0!important;border:0!important;color:#fff!important;background:#e11d2e!important;box-shadow:0 7px 18px rgba(225,29,46,.22)!important}[class*="st-key-delete_record_"] button p{font-size:0!important}[class*="st-key-delete_record_"] button span,[class*="st-key-remove_record_evidence_"] button span{color:#fff!important;font-size:1.25rem!important}[class*="st-key-delete_record_"] button:hover,[class*="st-key-remove_record_evidence_"] button:hover{background:#c8102e!important;box-shadow:0 10px 24px rgba(225,29,46,.3)!important}[class*="st-key-trip_voice_autofill"] button,.st-key-expense_voice_autofill button{color:#fff!important;background:linear-gradient(135deg,#1f9d60,#27b974)!important;box-shadow:0 8px 20px rgba(31,157,96,.22)!important}[class*="st-key-trip_voice_autofill"] button:disabled,.st-key-expense_voice_autofill button:disabled{color:#fff!important;background:#8fd5ae!important;opacity:.72!important}
[class*="st-key-evidence_image_frame_"]{position:relative!important;width:min(500px,calc(100% - 18px))!important;overflow:visible!important}[class*="st-key-evidence_image_frame_"] [class*="st-key-remove_record_evidence_"]{position:absolute!important;z-index:20!important;top:-13px!important;right:-13px!important;width:38px!important;height:38px!important}[class*="st-key-remove_record_evidence_"] button{display:flex!important;align-items:center!important;justify-content:center!important;gap:0!important;min-width:38px!important;width:38px!important;height:38px!important;min-height:38px!important;padding:0!important;border-radius:50%!important}[class*="st-key-remove_record_evidence_"] button>div{display:flex!important;align-items:center!important;justify-content:center!important;gap:0!important;width:100%!important;height:100%!important}[class*="st-key-remove_record_evidence_"] button p{display:none!important;width:0!important;margin:0!important;padding:0!important}[class*="st-key-remove_record_evidence_"] button span,[class*="st-key-remove_record_evidence_"] button [data-testid="stIconMaterial"]{display:grid!important;place-items:center!important;width:24px!important;height:24px!important;margin:0!important;padding:0!important;line-height:24px!important;font-size:1.35rem!important;transform:none!important}
div[data-testid="stMetric"]{background:linear-gradient(145deg,#f8fbff,#eef6ff);border:1px solid #d6e7f7;border-radius:16px;padding:13px 16px;box-shadow:0 5px 16px rgba(0,80,160,.05)}[data-testid="stMetricLabel"]{color:#6e7781;font-weight:700}[data-testid="stMetricValue"]{font:800 1.28rem 'Manrope';color:#0066cc}.profit-loss-card{min-height:91px;padding:13px 16px;border:1px solid #d6e7f7;border-radius:16px;background:linear-gradient(145deg,#f8fbff,#eef6ff);box-shadow:0 5px 16px rgba(0,80,160,.05)}.profit-loss-card span{display:block;color:#6e7781;font-weight:700}.profit-loss-card strong{display:block;margin-top:4px;color:#0066cc;font:800 1.28rem 'Manrope'}.profit-loss-card.negative strong{color:#d70015}[data-testid="stDataFrame"]{border:1px solid var(--line);border-radius:15px;overflow:hidden;box-shadow:0 8px 24px rgba(34,63,68,.06)}[data-testid="stAlert"]{border-radius:14px}details{border:1px solid var(--line)!important;border-radius:13px!important;background:rgba(255,255,255,.78)!important}
@media(max-width:700px){.block-container{padding:4.5rem .85rem 4rem}.app-hero{padding:17px}.status-pill{display:none}[data-testid="stTabs"] [data-testid="stTab"]{padding:8px 10px;font-size:.75rem}.flow-strip{overflow-x:auto}.flow-step{white-space:nowrap}.page-intro p{font-size:.82rem}}
</style>
<style>
[class*="st-key-view_record_"] button,[class*="st-key-balance_"] button,[class*="st-key-upi_"] button,[class*="st-key-received_"] button,[class*="st-key-delete_record_"] button{border-radius:50%!important;width:38px!important;min-width:38px!important;height:38px!important;min-height:38px!important;padding:0!important;font-weight:800!important}
[class*="st-key-balance_"] button{background:#0071e3!important;color:white!important;border:0!important}
[class*="st-key-upi_"] button{background:#ffd324!important;color:#242424!important;border:0!important}
[class*="st-key-received_"] button{background:white!important;color:#13a957!important;border:2px solid #13a957!important}
[class*="st-key-received_done_"] button{background:#13a957!important;color:white!important}
[class*="st-key-receipt_draft_"]{min-width:38px!important;width:38px!important}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"]{position:relative;display:flex!important;align-items:center;justify-content:center;box-sizing:border-box;width:38px!important;height:38px!important;min-height:38px!important;margin:0!important;padding:0!important;border:2px solid #13a957;border-radius:50%;background:white;cursor:pointer}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"]>span{opacity:0!important;margin:0!important;width:0!important;min-width:0!important}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"] [data-testid="stMarkdownContainer"]{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:0!important;margin:0!important;pointer-events:none}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"] p{margin:0!important;color:#13a957;font-size:25px!important;font-weight:800;line-height:1!important}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"]:has(input:checked){background:#13a957}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"]:has(input:checked) p{color:white}
[class*="st-key-receipt_draft_"] label[data-baseweb="checkbox"]:focus-within{outline:2px solid #0071e3;outline-offset:2px}
[class*="st-key-balance_"] button:disabled,[class*="st-key-upi_"] button:disabled{opacity:.45!important}
[class*="st-key-received_"] button:disabled{opacity:.65!important}
</style>
<div class="app-hero"><div class="brand-row"><img class="brand-mark" src="APP_LOGO_DATA" alt="Oneshot logo" style="object-fit:contain"/><div><div class="brand"><span>Oneshot</span></div><div class="subtitle">One record. Every operations report.</div></div></div><div class="status-pill"><span class="status-dot"></span>WORKSPACE READY</div></div>
""".replace('APP_LOGO_DATA', 'data:image/png;base64,' + base64.b64encode(APP_LOGO.read_bytes()).decode('ascii')), unsafe_allow_html=True)
if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam", "Nikhat", "Vinod", "Nikhil"}:
    render_sid_styles()
    render_sid_header(APP_LOGO, current_user)
    if current_user == 'Vijay':
        st.html(ROOT / 'src' / 'vijay_workspace.css')
    if current_user in {'Sid', 'Vinod'}:
        st.markdown('''<style>
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(1):before{content:'home'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(2):before{content:'calendar_month'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(3):before{content:'work'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(4):before{content:'bar_chart'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(5):before{content:'history'}
        </style>''',unsafe_allow_html=True)
    if current_user == 'Nikhil':
        st.markdown('''<style>
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(1):before{content:'home'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(2):before{content:'calendar_add_on'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(3):before{content:'layers'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(4):before{content:'calendar_month'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(5):before{content:'work'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(6):before{content:'bar_chart'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(7):before{content:'history'}
        @media(min-width:751px){.stTabs [data-baseweb="tab-list"]{overflow-x:auto!important;overflow-y:hidden!important;gap:3px!important}[data-testid="stTabs"] [data-testid="stTab"]{padding:7px 8px!important}}
        </style>''', unsafe_allow_html=True)
    if current_user == 'Ajit':
        render_ajit_navigation_styles()
    if current_user == 'Nikhat':
        st.markdown('''<style>
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(1):before{content:'layers'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(2):before{content:'calendar_month'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(3):before{content:'work'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(4):before{content:'bar_chart'}
        [data-testid="stTabs"] [data-testid="stTab"]:nth-child(5):before{content:'history'}
        </style>''', unsafe_allow_html=True)
    if current_user in {'Ajit', 'Manish'}:
        render_ajit_payment_styles()
    if current_user == 'Manish':
        st.markdown('<style>.st-key-sid_vehicle_panel{min-height:350px!important}@media(max-width:750px){.st-key-sid_vehicle_panel{min-height:0!important}}</style>', unsafe_allow_html=True)
    if current_user in {"Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}:
        st.markdown('''<style>
        .st-key-sid_entry_preview .profit-loss-card{min-height:64px;padding:7px 11px;border-radius:14px;border-color:#e3edff;background:linear-gradient(120deg,#f4faff,#e3efff)}
        .st-key-sid_entry_preview .profit-loss-card span{font-size:11px;color:#101a44}
        .st-key-sid_entry_preview .profit-loss-card strong{font-size:20px;line-height:27px;margin-top:0}
        @media(max-width:750px){.st-key-sid_entry_preview .profit-loss-card{min-height:76px;padding:7px}.st-key-sid_entry_preview .profit-loss-card span{font-size:10px;line-height:13px}.st-key-sid_entry_preview .profit-loss-card strong{font-size:clamp(12px,3.35vw,16px);line-height:24px;overflow-wrap:anywhere}}
        </style>''', unsafe_allow_html=True)
    with st.container(key="sid_logout"):
        st.button('Logout', icon=':material/logout:', key='logout', on_click=logout)
else:
    _, logout_column = st.columns([8, 1])
    logout_column.button('Logout', icon=':material/logout:', key='logout', on_click=logout)
if current_user == 'Sid' and (pnl_request := st.session_state.pop('dashboard_pnl_request', None)):
    st.session_state['report_from_v2'], st.session_state['report_to_v2'] = pnl_request
    st.session_state['report_type'] = 'P&L'
    st.session_state['pnl_ownership_filter'] = 'Both'
    st.session_state['pnl_vehicle_filter'] = 'All'
    st.session_state['dashboard_pnl_jump'] = True
    st.session_state['report_apply_requested'] = True
hidden_tabs = []
if not can_use_direct_expenses and current_user != "Vijay":
    hidden_tabs.append(2)
if not can_generate_reports:
    hidden_tabs.append(4)
if not is_special_member:
    hidden_tabs.append(5)
if hidden_tabs:
    hidden_tab_css = "".join(
        f'[data-baseweb="tab-list"] [data-testid="stTab"]:nth-child({index}){{display:none!important}}'
        for index in hidden_tabs
    )
    st.markdown(f"<style>{hidden_tab_css}</style>", unsafe_allow_html=True)
def remembered_tab(labels):
    requested = st.query_params.get('oneshot_tab')
    return requested if requested in labels else labels[0]


if current_user in {'Sid', 'Vinod'}:
    payment_tab_name = 'Ledger' if current_user == 'Sid' else 'Pending Payments'
    tab_names = ['Dashboard', 'Records', payment_tab_name, 'Generate Reports', 'Logs']
    dashboard_tab, records_tab, pending_tab, reports_tab, logs_tab = st.tabs(
        tab_names, default=remembered_tab(tab_names))
    new_tab = expense_tab = None
elif current_user == 'Nikhil':
    tab_names = ['Dashboard', 'New Entry', 'Direct Expenses', 'Records', 'Pending Payments', 'Generate Reports', 'Logs']
    dashboard_tab, new_tab, expense_tab, records_tab, pending_tab, reports_tab, logs_tab = st.tabs(
        tab_names, default=remembered_tab(tab_names))
elif current_user == 'Nikhat':
    tab_names = ['Direct Expenses','Records','Ledger','Generate Reports','Logs']
    expense_tab, records_tab, pending_tab, reports_tab, logs_tab = st.tabs(
        tab_names, default=remembered_tab(tab_names))
    new_tab = None
elif current_user == 'Vijay':
    tab_names = ['New Entry', 'Additional Payment', 'Records']
    new_tab, expense_tab, records_tab = st.tabs(tab_names, default=remembered_tab(tab_names))
    reports_tab = logs_tab = None
elif current_user in PENDING_PAYMENT_USERS:
    tab_names = ["New Entry", "Direct Expenses", "Records", "Ledger" if current_user == 'Ajit' else "Pending Payments", "Generate Reports", "Logs"]
    new_tab, expense_tab, records_tab, pending_tab, reports_tab, logs_tab = st.tabs(
        tab_names, default=remembered_tab(tab_names))
else:
    tab_names = ["New Entry", "Direct Expenses", "Records", "Generate Reports", "Logs"]
    new_tab, expense_tab, records_tab, reports_tab, logs_tab = st.tabs(tab_names, default=remembered_tab(tab_names))
if can_use_direct_expenses:
    st.html('<style>.st-key-refresh_expense_snapshot{display:none!important}</style>')
    st.button('Refresh saved expenses', key='refresh_expense_snapshot')
components.html(tab_persistence_script(current_user), height=0, scrolling=False)

def finish_trip_save(payload, generation, approved=None):
    empty_vehicle = payload.get('company_name') == 'Empty Vehicle'
    if not empty_vehicle and not clean_text(payload.get('invoice_number')):
        st.error('Invoice number is required before saving a trip.')
        return
    if generation != st.session_state.get('new_entry_generation', 0):
        st.error('This entry was already saved or replaced. No duplicate was created.')
        return
    if payload.get('created_by') != current_user:
        raise ValueError('The signed-in user changed. Reopen the entry before saving.')

    try:
        saved = store.create_trip(payload, approved)
    except EntryDuplicateReview as exc:
        st.session_state.pop('_trip_date_confirmation', None)
        st.session_state[REVIEW_KEY] = {
            'user': current_user, 'payloads': [payload], 'groups': exc.groups,
            'generation': generation, 'date_confirmed': True,
        }
        st.rerun()
        return
    except ValueError as exc:
        st.error(str(exc))
        return
    except SQLAlchemyError:
        st.error('Could not save the entry. Please try again.')
        return
    st.session_state.pop(REVIEW_KEY, None)
    st.session_state.pop('_trip_date_confirmation', None)
    st.session_state['saved_entry_notice'] = f"Saved {request_label(saved, payload['trip_date'])}. Ready for another entry."
    st.session_state['reset_trip_form'] = True
    st.session_state['new_entry_generation'] = generation + 1
    st.rerun()


def dismiss_trip_month():
    st.session_state.pop('_trip_date_confirmation', None)


@st.dialog('Confirm entry date', on_dismiss=dismiss_trip_month)
def confirm_trip_month(payload, generation, approved=None):
    st.write(f"The date is set as {payload['trip_date']:%d %B %Y}. Are you sure you want to proceed?")
    if payload['trip_date'] > dt.date.today():
        st.warning('This is a future date. Check the day and month before saving.')
    yes, no = st.columns(2)
    if yes.button('Yes', type='primary', key='confirm_outside_month_yes'):
        finish_trip_save(payload, generation, approved)
    if no.button('No', key='confirm_outside_month_no'):
        dismiss_trip_month()
        st.rerun()


@st.fragment
def render_new_entry():
    with st.container(key="sid_entry_preview") if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"} else nullcontext():
        if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}:
            st.markdown('<div class="sid-page-title"><h1>New Trip Entry</h1><p>Add evidence once, review the details, and keep every report in sync.</p></div>', unsafe_allow_html=True)
        else:
            page_intro("Smart capture", "New trip entry", "Add evidence once, review the details, and keep every report in sync.", "✦")
            workflow_steps(["Add evidence", "Review details", "Save and add another"], 0)
        if saved_entry_notice:
            st.success(saved_entry_notice, icon="✅")
        entry_generation = st.session_state.setdefault("new_entry_generation", 0)
        entry_prefix = entry_state_prefix(entry_generation)
        st.session_state.setdefault(f"{entry_prefix}_vehicle_placed_by", LOGIN_VEHICLE_PLACERS.get(current_user, current_user))
        evidence_panel = st.container(border=True, key="sid_evidence_panel") if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"} else st
        if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}:
            title_col, c1, or_col, c2 = evidence_panel.columns([4.7, 2.1, .35, 2.3], vertical_alignment="center")
            title_col.markdown('<div class="sid-upload-title"><span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">' + PATHS['upload'] + '</svg></span><div><strong>Upload Photos or PDFs</strong><small>JPG, JPEG, PNG, WEBP, PDF (Max 200MB per file)</small></div></div>', unsafe_allow_html=True)
            or_col.markdown('<div class="sid-upload-or">or</div>', unsafe_allow_html=True)
        else:
            c1, c2 = evidence_panel.columns([4, 1.5])
        upload = c1.file_uploader("Upload photos or PDFs", type=["jpg", "jpeg", "png", "webp", "pdf"], accept_multiple_files=True, key=f"{entry_prefix}_upload", help="Upload the cheque, invoice, and any supporting evidence together.")
        photo = capture_photo(c2, entry_prefix)
        upload = [*(upload or []), *([photo] if photo is not None else [])]
        if upload:
            c1.button('Retry photo/file autofill', key=f'{entry_prefix}_retry_autofill',
                      on_click=retry_evidence, args=(entry_prefix,))
        invoice_filename = None
        if upload:
            invoice_filename = c1.selectbox(
                "Invoice evidence shown in Records", [item.name for item in upload], index=len(upload) - 1,
                key=f"{entry_prefix}_invoice_evidence", help="All files are used for autofill; only this invoice file is displayed in Records.",
            )
        removed, edited = reconcile_trip_evidence(
            st.session_state, entry_prefix, tuple(item.file_id for item in upload),
        )
        if removed:
            retry_evidence(entry_prefix)
            for field in ("shipment_invoice_brand", "shipment_number", "bisleri_invoice_detected", "unloading_charges"):
                key = f"{entry_prefix}_{field}"
                st.session_state.pop(key, None)
                edited.pop(key, None)
            dismiss_trip_month()

        files = evidence(upload, None)
        if current_user == "Vijay":
            st.session_state[f"{entry_prefix}_invoice_slots"] = len({hashlib.sha256(file["data"]).digest() for file in files})
        filled_keys = set()
        before = {}
        if upload:
            before = trip_field_values(st.session_state, entry_prefix)
            autofill(files, "", entry_prefix)
            st.session_state.update(edited)
            filled_keys = {
                key for key, value in trip_field_values(st.session_state, entry_prefix).items()
                if key not in edited and value != before.get(key)
                and not key.endswith("_evidence_hash")
            }
        with st.container(border=current_user not in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}):
            layout_targets = {}
            values = trip_form(
                entry_prefix, business_memory, allowed_entry_branches,
                simplified=current_user == "Manish", layout_targets=layout_targets, has_upload=bool(upload),
            )
            if filled_keys:
                # Capture invoice widgets populated by the split invoice list,
                # and remarks generated from the extracted trip details.
                for key, value in trip_field_values(st.session_state, entry_prefix).items():
                    field = key.removeprefix(f"{entry_prefix}_")
                    if key in edited or value == before.get(key):
                        continue
                    if field in {"remarks", "remarks_generated"} or (
                        f"{entry_prefix}_invoice_numbers" in filled_keys
                        and re.fullmatch(r"invoice_number(?:_\d+)?", field)
                    ):
                        filled_keys.add(key)
                remember_trip_autofill(st.session_state, entry_prefix, before, filled_keys)
            repair_reason_missing = values["simplified"] and number(values["repairs_maintenance"]) > 0 and not clean_text(values["repair_reason"])
            invalid_operational_date = values['date'] is None or values['date'] < OPERATIONS_START
            if invalid_operational_date:
                st.error('Choose a date in 2026 or later before saving.')
            empty_vehicle = values['company_name'] == 'Empty Vehicle'
            missing_invoice = not empty_vehicle and not clean_text(values.get('invoice_number'))
            if values.get("incomplete_bisleri_invoices"):
                st.caption("Enter a distinct invoice number for each Bisleri invoice.")
                missing_invoice = True
            elif missing_invoice:
                st.caption('Invoice number is required before saving a trip.')
            if empty_vehicle:
                save_disabled = (not values['vehicle_number'] or not values['from_location']
                                 or not values['to_location'] or invalid_operational_date)
            else:
                save_disabled = (not values['branch'] or not values['company_name']
                                 or not values['vehicle_number'] or missing_invoice or repair_reason_missing
                                 or invalid_operational_date
                                 or values['invalid_new_company']
                                 or (current_user == 'Nitish' and not values['from_location']))
            save_target = layout_targets['save'] if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"} else st
            if save_target.button("Save and Add Another" if current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"} else "Save and Another Entry", type="primary", disabled=save_disabled, key=f"{entry_prefix}_save", use_container_width=current_user in {"Sid", "Vijay", "Ajit", "Manish", "Gopal", "Nitish", "Ashok", "Shyam"}):
                payload = {**trip_payload(values, files, invoice_filename), 'created_by': current_user}
                if entry_date_requires_confirmation(values['date'], dt.date.today()):
                    st.session_state['_trip_date_confirmation'] = (payload, entry_generation)
                else:
                    finish_trip_save(payload, entry_generation)
            elif (
                not empty_vehicle and (values.get('invoice_number') or values.get('lr_number'))
                and st.query_params.get('oneshot_tab', 'New Entry') == 'New Entry'
                and not st.session_state.get(REVIEW_KEY) and not st.session_state.get('_trip_date_confirmation')
            ):
                identifiers = (entry_generation, values.get('invoice_number'), values.get('lr_number'),
                               tuple(item.file_id for item in upload))
                if st.session_state.get('_entry_duplicate_prompt') != identifiers:
                    probe = {'company_name': values['company_name'], 'invoice_number': values['invoice_number'],
                             'lr_number': values.get('lr_number'), 'created_by': current_user}
                    groups = matching_entry_groups([probe], normalization_rows, current_user)
                    if groups:
                        preview_only = (save_disabled or values.get('revenue') is None
                                        or not values.get('from_location') or not values.get('to_location'))
                        if preview_only:
                            revenue, _ = trip_freight(values)
                            payload = {**probe, 'trip_date': values['date'], 'vehicle_number': values['vehicle_number'],
                                       'from_location': values['from_location'], 'to_location': values['to_location'],
                                       'revenue': revenue}
                        else:
                            payload = {**trip_payload(values, files, invoice_filename), 'created_by': current_user}
                        st.session_state['_entry_duplicate_prompt'] = identifiers
                        st.session_state[REVIEW_KEY] = {
                            'user': current_user, 'payloads': [payload], 'groups': groups,
                            'generation': entry_generation, 'date_confirmed': False,
                            'preview_only': preview_only,
                        }
        if confirmation := st.session_state.get('_trip_date_confirmation'):
            confirm_trip_month(*confirmation)
        elif review := st.session_state.get(REVIEW_KEY):
            if review.get('generation') == entry_generation:
                def continue_entry(approved):
                    payload = review['payloads'][0]
                    if not review['date_confirmed'] and entry_date_requires_confirmation(payload['trip_date'], dt.date.today()):
                        st.session_state.pop(REVIEW_KEY, None)
                        st.session_state['_trip_date_confirmation'] = (payload, entry_generation, approved)
                        st.rerun()
                    else:
                        finish_trip_save(payload, entry_generation, approved)

                review_entry_duplicates(store, current_user, continue_entry)

if new_tab is not None:
    with new_tab:
        if current_user == "Vijay":
            def invoice_payload(values, file):
                payload = vijay_workbook_payload(values)
                payload["dtr_data"].pop(DOCUMENT, None)
                payload.update(file_values([file]))
                return payload

            economical = str(secret("VIJAY_INVOICE_SCANNER_ENABLED") or "").lower() in {"1", "true", "yes"}
            if economical:
                from src.vijay_phone_scanner import read_vijay_invoice

            render_invoice_entry(store, current_user, normalization_rows, BRANCHES,
                read_vijay_invoice if economical else extract_intake,
                secret("VIJAY_GEMINI_API_KEY") if economical else secret("GEMINI_API_KEY"),
                secret("GEMINI_MODEL"), invoice_payload, economical=economical,
            )
        else:
            render_new_entry()

@st.fragment
def render_direct_expenses():
    if not can_use_direct_expenses:
        st.warning("Direct Expenses is not available for your account.")
    page_intro("Expense capture", "Direct expense", "Turn bills and receipts into clean, categorised expense records.", "₹")
    workflow_steps(["Add receipt", "Categorise", "Save and add another"], 0)
    if st.session_state.pop("reset_expense_form", False):
        clear_expense_state(st.session_state)
    if saved_expense_notice := st.session_state.pop("saved_expense_notice", None):
        st.success(saved_expense_notice, icon="✅")
    if st.session_state.get("_expense_snapshot_dirty"):
        st.html('<span data-oneshot-expense-snapshot-dirty hidden></span>')
    expense_generation = st.session_state.setdefault("direct_expense_generation", 0)
    expense_prefix = expense_state_prefix(expense_generation)
    seed_expense_date(st.session_state, current_user, expense_prefix)
    c1, c2 = st.columns([4, 1.5])
    expense_upload = c1.file_uploader("Attach bills or receipts", type=["jpg", "jpeg", "png", "webp", "pdf"], accept_multiple_files=True, key=f"{expense_prefix}_upload", disabled=not can_use_direct_expenses)
    expense_photo = capture_photo(c2, expense_prefix, disabled=not can_use_direct_expenses)
    expense_upload = [*(expense_upload or []), *([expense_photo] if expense_photo is not None else [])]
    if expense_upload:
        c1.button('Retry photo/file autofill', key=f'{expense_prefix}_retry_autofill',
                  on_click=retry_evidence, args=(expense_prefix,))
    expense_files = evidence(expense_upload, None)
    if expense_upload:
        autofill(evidence(expense_upload, None), "", expense_prefix, "EXPENSE")
    with st.container(border=True):
        is_manish = current_user == "Manish"
        if clean_text(st.session_state.get(f"{expense_prefix}_vehicle")):
            st.session_state[f"{expense_prefix}_vehicle"] = canonical_vehicle_number(st.session_state[f"{expense_prefix}_vehicle"])
        if current_user == "Nikhat":
            c1, c2, c3, c4, c5 = st.columns(5)
            expense_beneficiary, expense_vehicle, expense_driver = expense_identity_inputs(expense_prefix, c3, c5, normalization_rows, c4)
            v = {
                "date": c1.date_input("Date *", format="DD/MM/YYYY", key=f"{expense_prefix}_date", min_value=OPERATIONS_START, on_change=mark_expense_date_manual, args=(expense_prefix,)),
                "invoice_number": c2.text_input("Invoice No:", key=f"{expense_prefix}_invoice_number", placeholder="e.g., INV-1234"),
                "beneficiary_name": expense_beneficiary,
                "driver_name": expense_driver,
                "vehicle_number": expense_vehicle,
            }
        else:
            c1, c2, c3, c4 = st.columns(4)
            expense_beneficiary, expense_vehicle, expense_driver = expense_identity_inputs(expense_prefix, c2, c4, normalization_rows, c3)
            v = {
                "date": c1.date_input("Date *", format="DD/MM/YYYY", key=f"{expense_prefix}_date", min_value=OPERATIONS_START, on_change=mark_expense_date_manual, args=(expense_prefix,)),
                "invoice_number": "",
                "beneficiary_name": expense_beneficiary,
                "driver_name": expense_driver,
                "vehicle_number": expense_vehicle,
            }
        branch_choices = allowed_entry_branches
        expense_branch_key = f"{expense_prefix}_branch"
        if len(branch_choices) == 1:
            st.session_state[expense_branch_key] = branch_choices[0]
        current_expense_branch = clean_text(st.session_state.get(expense_branch_key))
        if current_expense_branch not in branch_choices:
            current_expense_branch = branch_choices[0] if len(branch_choices) == 1 else ""
            st.session_state[expense_branch_key] = current_expense_branch
        c1, c2, c3 = st.columns(3)
        v["branch"] = c1.selectbox(
            "Branch *", ["", *branch_choices],
            index=["", *branch_choices].index(current_expense_branch), key=expense_branch_key,
            disabled=len(branch_choices) == 1, placeholder="Select a branch",
        )
        v["vehicle_capacity"] = c2.text_input("Vehicle Capacity", key=f"{expense_prefix}_vehicle_capacity", placeholder="e.g., 10 MT")
        v["ownership_type"] = c3.selectbox("Own or Outside", ["", "Own", "Outside"], key=f"{expense_prefix}_ownership_type", placeholder="Select ownership")
        c1, c2 = st.columns(2)
        v["beneficiary_account_number"] = c1.text_input("Bank A/C No:", key=f"{expense_prefix}_bank_account", placeholder="e.g., 0206101019660")
        v["beneficiary_ifsc_code"] = c2.text_input("IFSC Code", key=f"{expense_prefix}_ifsc", placeholder="e.g., ICIC0001234")
        st.markdown("#### Expense breakdown")
        cols = st.columns(3)
        if is_manish:
            visible_expense_columns = MANISH_DIRECT_EXPENSE_COLUMNS
        elif current_user == "Nikhat":
            visible_expense_columns = NIKHAT_DIRECT_EXPENSE_COLUMNS
        else:
            visible_expense_columns = STANDARD_DIRECT_EXPENSE_COLUMNS
        for category in ALL_DIRECT_EXPENSE_COLUMNS:
            v[category] = 0.0
        for i, category in enumerate(visible_expense_columns):
            if category in DIRECT_EXPENSE_COLUMNS:
                category_key = DIRECT_EXPENSE_COLUMNS.index(category)
            else:
                category_key = category.casefold().replace(" ", "_")
            v[category] = cols[i % 3].number_input(f"{category} (₹)", min_value=0.0, value=None, placeholder="e.g., 5,000", key=f"{expense_prefix}_category_{category_key}")
        active_period_categories = [category for category in PERIOD_EXPENSE_CATEGORIES if number(v.get(category))]
        period_columns = st.columns(2)
        for index, category in enumerate(active_period_categories):
            period_columns[index].caption(category)
            v[f"{category}_period"] = period_columns[index].date_input(
                "Period", value=(v["date"], v["date"]), format="DD/MM/YYYY",
                min_value=OPERATIONS_START,
                key=f"{expense_prefix}_period_{category.casefold().replace(' ', '_')}",
            )
        invalid_period = any(not normalize_period(v.get(f"{category}_period")) for category in active_period_categories)
        if invalid_period:
            st.caption("Select both the start and end date for each expense period.")
        expense_categories = [category for category in visible_expense_columns if number(v[category])]
        expense_generated_remark = expense_auto_remark(v["vehicle_number"], v["beneficiary_name"], expense_categories, v["date"])
        if clean_text(v["vehicle_number"]) or clean_text(v["beneficiary_name"]) or expense_categories:
            sync_auto_remark(f"{expense_prefix}_remarks", expense_generated_remark)
        v["remarks"] = st.text_area("Remarks", key=f"{expense_prefix}_remarks", placeholder="Auto-filled from the expense details")
        st.markdown("#### Mode of payment")
        st.caption("Fill every mode used for this expense.")
        payment_columns = st.columns(5 if is_manish else 4)
        for col, (label, field) in zip(payment_columns, PAYMENT_FIELDS.items()):
            v[field] = col.number_input(f"{label} (₹)", min_value=0.0, value=None, placeholder="e.g., 5,000", key=f"{expense_prefix}_{field}")
        if is_manish:
            v["card"] = payment_columns[-1].number_input("Card (₹)", min_value=0.0, value=None, placeholder="e.g., 5,000", key=f"{expense_prefix}_card")
            v["cardholders_name"] = st.text_input("Cardholders Name", key=f"{expense_prefix}_cardholders_name", placeholder="e.g., Manish Jha")
        else:
            v["card"], v["cardholders_name"] = 0.0, ""
        if number(v["diesel_advance"]) > 0:
            pump_col, card_col = st.columns(2)
            v["diesel_pump_name"] = pump_col.text_input("Add Pumps", key=f"{expense_prefix}_diesel_pump_name", placeholder="e.g., HP Petrol Pump")
            v["card_name"] = card_col.text_input("Card Name", key=f"{expense_prefix}_card_name", placeholder="e.g., HPCL DriveTrack")
        else:
            v["diesel_pump_name"], v["card_name"] = "", ""
        expense_total = sum(number(v[name]) for name in ALL_DIRECT_EXPENSE_COLUMNS)
        paid_total = sum(number(v[field]) for field in PAYMENT_FIELDS.values()) + number(v["card"])
        c1, c2 = st.columns(2)
        c1.metric("Total direct expense", format_inr(expense_total))
        c2.metric("Payment modes total", format_inr(paid_total))
        if paid_total and abs(expense_total - paid_total) > 0.01:
            st.warning("Expense total and payment-mode total do not match. Review before saving.")
        invalid_expense_date = v['date'] is None or v['date'] < OPERATIONS_START
        if invalid_expense_date:
            st.error('Choose an expense date in 2026 or later.')
        missing_unloading_vehicle = (
            number(v["Unloading charges"]) > 0 and not canonical_vehicle_number(v["vehicle_number"])
        )
        if missing_unloading_vehicle:
            st.error("Enter a vehicle number for Unloading charges.")
        if expense_total <= 0:
            st.caption('Enter at least one expense amount before saving.')
        save_disabled = (
            not can_use_direct_expenses or not v["branch"] or invalid_period or invalid_expense_date
            or missing_unloading_vehicle or expense_total <= 0
        )
        save_another_expense = st.button(
            "Save & Add Another", type="primary", key=f"{expense_prefix}_save_another",
            disabled=save_disabled,
        )
        if save_another_expense:
            if expense_generation != st.session_state.get('direct_expense_generation', 0):
                st.warning('This expense form was already saved. Open the next entry before saving again.')
                return
            try:
                saved = store.create({
                    **expense_payload(v, expense_files), "created_by": current_user,
                })
            except SQLAlchemyError:
                st.error("The expense save could not be confirmed. Check Records before retrying.")
                return
            # The store commits the record and its audit revision together.
            remember_expense_date(st.session_state, current_user, v['date'])
            st.session_state["saved_expense_notice"] = f"Saved {request_label(saved, v['date'])}. Ready for another expense."
            st.session_state["reset_expense_form"] = True
            st.session_state["direct_expense_generation"] = expense_generation + 1
            st.session_state["_expense_snapshot_dirty"] = True
            ctx = get_script_run_ctx()
            st.rerun(scope="fragment" if ctx and ctx.fragment_ids_this_run else "app")

if expense_tab is not None:
    with expense_tab:
        if current_user == "Vijay":
            render_additional_payment(store, current_user, normalization_rows)
        else:
            render_direct_expenses()

@st.fragment
def render_additional_lr_invoices(request_number):
    if st.button("View additional invoices", icon=":material/description:", key=f"lr_extra_{request_number}"):
        for item in store.get_attachments(lr_attachment_key(request_number)):
            st.download_button(
                item["filename"], item["payload"], file_name=item["filename"],
                mime=item["mime_type"], key=f'lr_attachment_{item["id"]}', on_click="ignore",
            )


@st.fragment
def record_edit_control(record):
    # Open the dialog without rebuilding every tab, report, and database snapshot.
    if st.button('', icon=':material/edit:', help='Edit record / View invoice evidence',
                 key=f"view_record_{record['request_number']}", use_container_width=True):
        st.session_state.pop(f"record_edit_saved_{record['request_number']}", None)
        latest = store.get(record['request_number'])
        if latest and not latest.get('is_archived') and latest.get('status') != 'Cancelled':
            view_record(latest)
        else:
            st.warning('This record is no longer active. Refresh Records.')


def save_invoice_receipt(request_number, key, saved_received):
    if current_user not in {'Shyam', 'Vijay'}:
        return
    receipts = st.session_state.setdefault('_saved_lr_receipts', {})
    received = st.session_state[key]
    try:
        store.mark_invoice_received(request_number, current_user, received=received)
    except (ValueError, SQLAlchemyError):
        st.session_state[key] = receipts.get(request_number, saved_received)
        st.toast('Could not update LR status. Refresh Records and try again.', icon='⚠️')
    else:
        receipts[request_number] = received


@st.fragment
def render_invoice_receipt(request_number, key, saved_received, status_slot):
    received = st.checkbox('✓', key=key, on_change=save_invoice_receipt,
                           args=(request_number, key, saved_received))
    status_slot.markdown(
        '<span class="sr-status received">✓ LR Received</span>' if received
        else '<span class="sr-status">◷ LR Pending</span>',
        unsafe_allow_html=True,
    )


@st.fragment
def render_dashboard_tab():
    rows = normalization_rows
    ctx = get_script_run_ctx()
    if ctx and ctx.fragment_ids_this_run:
        try:
            fresh_rows, _, _, _ = store.dashboard_snapshot(include_payments=False)
        except SQLAlchemyError:
            st.warning("The dashboard could not refresh. Showing the last loaded records.")
        else:
            rows = project_vijay_records(fresh_rows)
    if notice := st.session_state.pop('dashboard_duplicate_notice', None):
        st.success(notice)
    groups = duplicate_records(rows, include_originals=True) if current_user == 'Sid' else []
    render_dashboard(current_user, rows, groups, pnl_reporting.branch_pnl_summary,
                     lambda groups: review_duplicates(current_user, groups, store, duplicate_records))


if current_user in {'Sid', 'Vinod', 'Nikhil'}:
    with dashboard_tab:
        render_dashboard_tab()

def records_page(rows, scope, page_control, previous_control, next_control):
    page_size = 25
    page_count = (len(rows) + page_size - 1) // page_size
    if page_count <= 1:
        return 0, rows
    key = "records_page_" + hashlib.sha256(repr((scope, page_count)).encode()).hexdigest()[:16]
    page = page_control.selectbox(
        "Record page", range(1, page_count + 1), key=key,
        format_func=lambda value: f"Page {value} of {page_count}", label_visibility="collapsed",
    )

    def move_page(step):
        st.session_state[key] = max(1, min(page_count, st.session_state[key] + step))

    previous_control.button("‹", key=f"{key}_previous", disabled=page == 1,
                            help="Previous page", on_click=move_page, args=(-1,))
    next_control.button("›", key=f"{key}_next", disabled=page == page_count,
                        help="Next page", on_click=move_page, args=(1,))
    start = (page - 1) * page_size
    return start, rows[start:start + page_size]


@st.fragment
def render_records():
    with st.container(key=f'{current_user.casefold()}_records' if current_user in {'Shyam', 'Sid', 'Nikhat', 'Vijay', 'Ajit', 'Nitish', 'Gopal', 'Manish', 'Ashok'} else 'standard_records'):
        designed_records = current_user in {'Shyam', 'Sid', 'Nikhil', 'Nikhat', 'Vijay', 'Ajit', 'Nitish', 'Gopal', 'Manish', 'Ashok'}
        if designed_records:
            from src.shyam_records_design_v2 import styles as records_styles, heading as records_heading, leaderboard as records_board, TRUCK as records_truck
            records_styles(current_user.casefold())
            records_heading_slot = st.empty()
        else:
            page_intro("", "Records", "Find, review, edit, and manage every saved operations record.", "▤")
        st.markdown('<style>.st-key-records_edit_refresh_trigger{display:none!important}</style>', unsafe_allow_html=True)
        with st.container(key='records_edit_refresh_trigger'):
            st.button('Refresh edited records', key='records_edit_refresh_button')
        edited_rows = st.session_state.get('_records_edited_rows', {})
        all_record_rows = [edited_rows.get(row['request_number'], row) for row in normalization_rows]
        if edited_number := st.session_state.pop('_records_edit_request_number', None):
            all_record_rows, fresh_record = replace_saved_record(
                all_record_rows, edited_number, store.get, project_vijay_records,
            )
            if fresh_record:
                st.session_state.setdefault('_records_edited_rows', {})[edited_number] = fresh_record
            if notice := st.session_state.pop('_records_edit_notice', None):
                st.toast(notice, icon='✅', duration=5)
        rows = list(all_record_rows)
        if record_branch_scope:
            rows = [
                row for row in rows
                if canonical_branch(row.get("branch")).casefold() == canonical_branch(record_branch_scope).casefold()
                or (current_user == "Vijay" and is_vijay_workbook_record(row))
                or (
                    row.get("report_scope") == "Expense"
                    and clean_text(row.get("created_by")) == current_user
                    and not clean_text(row.get("branch"))
                )
            ]
            if current_user != "Vijay":
                st.caption(f"Your account can access {record_branch_scope} records only.")
        if current_user in PRIVATE_RECORD_USERS:
            rows = [row for row in rows if can_view_record(current_user, row)]
            st.caption(f"Your account can access records created by {current_user} only.")
        scoped_rows = list(rows)
        unapproved_companies = [row for row in scoped_rows if is_unapproved_company(row)]
        if current_user in COMPANY_REVIEW_USERS and unapproved_companies:
            st.info(f'{len(unapproved_companies)} trip(s) have older company names to review. '
                    f'Select “{NEEDS_COMPANY_REVIEW}” in Company Name to find them.')
        record_type = TRIP_RECORDS
        today = dt.date.today()
        filter_from = today.replace(day=1)
        filter_to = today
        if rows:
            if not designed_records:
                st.markdown("#### Filter records")
            with st.container(key=f'{current_user.casefold()}_records_filters' if designed_records else 'standard_records_filters'):
                applied_filters = render_filters(scoped_rows, current_user, today, CUSTOM_COMPANIES)
            filter_from, filter_to = applied_filters['start'], applied_filters['end']
            record_type = applied_filters['record_type']
            vehicle_filter = applied_filters['vehicle']
            branch_filter = applied_filters['branch']
            company_filter = applied_filters['company']
            placed_by_filter = applied_filters['placer'] if record_type == TRIP_RECORDS else 'All'
            ownership_filter = applied_filters['ownership'] if record_type == TRIP_RECORDS else 'Both'
            identifier_rows = (
                filter_identifiers(scoped_rows, applied_filters)
                if applied_filters.get('lr_number') or applied_filters.get('invoice_number') else scoped_rows
            )
            type_rows = filter_record_type(identifier_rows, record_type)
            if record_type == DIRECT_EXPENSES:
                type_rows = filter_direct_expenses(type_rows,
                    None if applied_filters['amount'] == 'All' else applied_filters['amount'],
                    applied_filters['heading'])
            date_filtered_rows = [row for row in type_rows if filter_from <= as_date(row.get("trip_date")) <= filter_to]
            def company_matches(row):
                if company_filter == 'All':
                    return True
                if current_user in COMPANY_REVIEW_USERS and company_filter == NEEDS_COMPANY_REVIEW:
                    return is_unapproved_company(row)
                return clean_text(row.get('company_name')).casefold() == company_filter.casefold()
            rows = [row for row in date_filtered_rows if
                    (branch_filter == "All" or canonical_branch(row.get("branch")).casefold() == canonical_branch(branch_filter).casefold())
                    and company_matches(row)
                    and
                    (placed_by_filter == "All" or canonical_vehicle_placer(unpack(row.get("dtr_data")).get("Veh Placed by")) == placed_by_filter)
                    and (vehicle_filter == "All" or canonical_vehicle_number(row.get("vehicle_number")) == vehicle_filter)
                    and ownership_matches(row.get("ownership_type"), ownership_filter)]
            outside_date_rows = []
            if not rows:
                outside_date_rows = outside_date_identifier_matches(type_rows, applied_filters)
                if outside_date_rows:
                    rows = [row for row in outside_date_rows
                            if (branch_filter == 'All' or canonical_branch(row.get('branch')).casefold() == canonical_branch(branch_filter).casefold())
                            and company_matches(row)]
                if rows:
                    saved_dates = ', '.join(sorted({f"{as_date(row.get('trip_date')):%d/%m/%Y}" for row in rows}))
                    st.warning(f'Matching LR/invoice records are saved with date {saved_dates}, outside the selected date range. '
                               'They are shown below so you can review and correct the existing records.')
        leaderboard_slot = st.empty()
        if designed_records:
            with records_heading_slot.container():
                heading_rows = scoped_rows if record_branch_scope else all_record_rows
                records_heading(sum(number(r.get('revenue')) for r in heading_rows
                                    if r.get('report_scope') != 'Expense'
                                    and filter_from <= as_date(r.get('trip_date')) <= filter_to),
                                'Total Revenue (Your Records)' if current_user in PRIVATE_RECORD_USERS else
                                f'Total Revenue ({record_branch_scope} Records)' if record_branch_scope else
                                'Total Revenue (All Branches)')
        if designed_records:
            live_title, live_evidence_filter, live_sort, page_control, page_prev, page_next = st.columns(
                [3.5, 3.4, .7, 1.25, .35, .35], vertical_alignment="center")
            shyam_range_slot = live_title.empty()
        else:
            live_title, live_evidence_filter, live_sort, page_control, page_prev, page_next = st.columns(
                [5, 3, 1, 1.4, .4, .4], vertical_alignment="center")
        if not designed_records:
            live_title.markdown("#### Live records")
        def persist_record_view_option(field, widget_key):
            if st.session_state.get('_logout_requested') or widget_key not in st.session_state:
                return
            saved_key = f'applied_records_filters_{current_user}'
            applied = dict(st.session_state.get(saved_key, {}))
            applied[field] = st.session_state[widget_key]
            st.session_state[saved_key] = applied
            st.query_params[f'oneshot_records_{current_user.casefold()}'] = encode_filters(applied)

        persisted_view = st.session_state.get(f'applied_records_filters_{current_user}', {})
        st.session_state.setdefault('records_without_invoice_evidence', persisted_view.get('without_evidence', False))
        st.session_state.setdefault('records_sort_arrow', persisted_view.get('order', '↓'))
        without_invoice_evidence = live_evidence_filter.toggle(
            "Show Records without Invoice Evidence", key="records_without_invoice_evidence",
            on_change=persist_record_view_option, args=('without_evidence', 'records_without_invoice_evidence'),
        )
        rows = filter_without_invoice_evidence(rows, without_invoice_evidence)
        sort_arrow = live_sort.segmented_control(
            "Record order", ["↓", "↑"], default="↓", key="records_sort_arrow",
            label_visibility="collapsed", help="↓ Newest to oldest · ↑ Oldest to newest",
            on_change=persist_record_view_option, args=('order', 'records_sort_arrow'),
        )
        if record_type == TRIP_RECORDS and can_view_trip_leaderboard(current_user):
            leaderboard_rows = branch_trip_leaderboard(
                row for row in rows if filter_from <= as_date(row.get("trip_date")) <= filter_to
            )
            date_label = (f"{filter_to:%B %Y}" if filter_from == filter_to.replace(day=1) and filter_to == today
                          else f"{filter_from:%d %b %Y} – {filter_to:%d %b %Y}")
            with leaderboard_slot.container():
                if not leaderboard_rows:
                    st.markdown(f"#### Trip Leaderboard · {date_label}")
                    st.caption("No trips match the selected filters.")
                elif designed_records:
                    records_board(leaderboard_rows, date_label)
                else:
                    st.markdown(f"#### Trip Leaderboard · {date_label}")
                    leaders = "".join(
                        f"<tr><td>{rank}</td><td>{escape(branch)}</td><td>{count}</td><td>{format_inr(revenue)}</td></tr>"
                        for rank, (branch, count, revenue) in enumerate(leaderboard_rows, 1)
                    )
                    st.markdown(
                        f'<table class="billtee-board"><thead><tr><th>Rank</th><th>Branch</th><th>Trip count</th><th>Total revenue</th></tr></thead><tbody>{leaders}</tbody></table>',
                        unsafe_allow_html=True,
                    )
        trip_record_count = sum(row.get("report_scope") != "Expense" for row in rows)
        expense_record_count = sum(row.get("report_scope") == "Expense" for row in rows)
        if not designed_records:
            st.caption(f"{trip_record_count} trip record(s) and {expense_record_count} direct expense record(s) listed.")
        if record_type == DIRECT_EXPENSES and current_user in EXPENSE_RECORD_SUMMARY_USERS:
            expense_export_rows = direct_expense_download_records(rows, scoped_rows, applied_filters, without_invoice_evidence)
            expense_export_rows = sort_records_by_date(expense_export_rows, "Oldest first" if sort_arrow == "↑" else "Newest first")
            if expense_export_rows:
                st.download_button(
                    "Download Excel", cached_expenses_excel(expense_export_rows),
                    f"Direct-Expenses-{filter_from}-{filter_to}.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="download_filtered_direct_expenses",
                    on_click="ignore",
                )
                trip_route_count = sum(bool(row.get('_trip_route_expense')) for row in expense_export_rows)
                if trip_route_count:
                    st.caption(f"Excel also includes {trip_route_count} trip-linked Route expense entry/entries from New Entry.")
        if not rows:
            st.info("No records match the selected filters.")
        else:
            rows = sort_records_by_date(rows, "Oldest first" if sort_arrow == "↑" else "Newest first")
            if current_user == "Manish":
                export_rows = [row for row in rows if can_view_record(current_user, row)]
                st.download_button(
                    "Download Excel", cached_records_excel(export_rows),
                    f"{current_user}-Records-{filter_from}-{filter_to}.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"download_{current_user.casefold()}_filtered_records",
                    on_click="ignore",
                )
            page_scope = (current_user, applied_filters, without_invoice_evidence, sort_arrow)
            page_start, visible_rows = records_page(rows, page_scope, page_control, page_prev, page_next)
            if not designed_records:
                st.caption(f"Showing records {page_start + 1}–{page_start + len(visible_rows)} of {len(rows)}.")
            table_key = f'{current_user.casefold()}_records_table' if designed_records else 'standard_records_table'
            if designed_records:
                title = 'Trip Records' if record_type == TRIP_RECORDS else 'Direct Expenses' if record_type == DIRECT_EXPENSES else 'Records'
                shyam_range_slot.markdown(f'<div class="sr-table-title"><span class="sr-table-icon">{records_truck}</span>{title}<small>{page_start + 1}–{page_start + len(visible_rows)} of {len(rows)} records</small></div>', unsafe_allow_html=True)
            with st.container(height=360 if designed_records else 420, border=True, key=table_key):
                show_notes = current_user == 'Shyam' and trip_record_count > 0
                noted_requests = set()
                if show_notes:
                    st.session_state.pop('_trip_note_changes', None)
                    trip_note_styles()
                    try:
                        noted_requests = store.trip_numbers_with_notes(
                            [row['request_number'] for row in visible_rows], current_user,
                        )
                    except SQLAlchemyError:
                        st.warning('Trip notes could not be loaded. Refresh Records to try again.')
                        show_notes = False
                has_delete_column = current_user in FULL_DELETE_USERS or current_user in SELF_DELETE_USERS
                action_names = ['edit']
                if current_user == 'Shyam' or (current_user == 'Vijay' and trip_record_count):
                    action_names.append('received')
                if has_delete_column:
                    action_names.append('delete')
                if show_notes:
                    action_names.append('notes')
                record_widths = [.75, 1.1, .8, .9, 1.1, 1.15, 1, *([.43] * len(action_names))]
                has_trip_rows = trip_record_count > 0
                has_expense_rows = expense_record_count > 0
                value_title = "Revenue / Amount" if has_trip_rows and has_expense_rows else ("Amount" if has_expense_rows else "Revenue")
                record_titles = ("Record", "LR No.", "Date", "Branch", "Vehicle", "Placed by", value_title, *([''] * len(action_names)))
                shyam_layout = designed_records
                if shyam_layout:
                    record_widths = [.3, .8, .85, 1.05, .7, .95, 1.15, 1.5, .9, 1.1, 1.35]
                    if show_notes:
                        record_widths[-1] = 1.65
                    value_title = 'Revenue (₹)' if value_title == 'Revenue' else value_title
                    record_titles = ('#', 'Branch', 'Trip Date', 'Vehicle No.', 'Vehicle Type', 'LR No.', 'Invoice No.', 'From – To', value_title, 'LR Status', 'Actions')
                value_column = 8 if shyam_layout else 6
                detail_count = 10 if shyam_layout else 7
                with st.container(key=f'{current_user.casefold()}_records_header' if designed_records else 'standard_records_header'):
                    header = st.columns(record_widths)
                for column, title in zip(header, record_titles):
                    if title:
                        column.markdown(f"**{title}**")
                if record_type == DIRECT_EXPENSES and current_user in EXPENSE_RECORD_SUMMARY_USERS:
                    header[value_column].caption(f"Total Figure = {format_inr(sum(number(row.get('amount')) for row in rows))}")
                for row_index, record in enumerate(visible_rows, page_start + 1):
                    request_number = record['request_number']
                    raw = unpack(record.get("dtr_data"))
                    with st.container(key=f"{current_user.casefold()}_record_row_{record['request_number']}") if shyam_layout else nullcontext():
                        columns = st.columns(record_widths, vertical_alignment="center")
                    if shyam_layout:
                        with columns[detail_count]:
                            action_columns = st.columns(len(action_names), gap="small")
                        actions = dict(zip(action_names, action_columns))
                    else:
                        actions = dict(zip(action_names, columns[detail_count:]))
                    if shyam_layout:
                        row_values = (
                            str(row_index),
                            canonical_branch(record.get('branch')) or '—',
                            f"{as_date(record.get('trip_date')):%d %b %Y}",
                            canonical_vehicle_number(record.get('vehicle_number')) or '—',
                            canonical_vehicle_capacity(record.get('vehicle_type') or raw.get('Vehicle Type')) or '—',
                            clean_text(raw.get('LR No.')) or '—',
                            dtr_invoice_text(record.get('invoice_number') or raw.get('Invoice No.')) or '—',
                            f"{clean_text(record.get('from_location') or raw.get('From')) or '—'} → {clean_text(record.get('to_location') or raw.get('To')) or '—'}",
                        )
                        for column, value in zip(columns, row_values):
                            column.markdown(f'<span class="sr-cell">{escape(value)}</span>', unsafe_allow_html=True)
                    else:
                        record_suffix = clean_text(record.get('request_number')).split('-')[-1].lstrip('0') or '1'
                        columns[0].write(f"Req- {record_suffix}")
                        columns[1].write(clean_text(raw.get('LR No.')) or "—")
                        columns[2].write(f"{as_date(record.get('trip_date')):%d/%m/%y}")
                        columns[3].write(canonical_branch(record.get("branch")) or "—")
                        columns[4].write(canonical_vehicle_number(record.get("vehicle_number")) or "—")
                        columns[5].write(canonical_vehicle_placer(raw.get("Veh Placed by")) or "—")
                    if current_user == "Vijay" and needs_attention(record, raw):
                        columns[6 if shyam_layout else 1].caption("⚠ Needs Attention")
                    is_expense_record = clean_text(record.get("report_scope")).casefold() == "expense"
                    displayed_value = record.get("amount") if is_expense_record else record.get("revenue")
                    if shyam_layout:
                        columns[value_column].markdown(f'<span class="sr-cell">{format_inr(number(displayed_value), 0)}</span>', unsafe_allow_html=True)
                    else:
                        columns[value_column].write(format_inr(number(displayed_value), 0))
                    with actions['edit']:
                        record_edit_control(record)
                    can_delete_visible_record = current_user == "Ajit" or can_delete_record(current_user, record)
                    can_mark_receipt = current_user == 'Shyam' or (
                        current_user == 'Vijay' and record.get('created_by') == current_user
                    )
                    if can_mark_receipt and not is_expense_record:
                        received = raw.get('_hard_copy_received_by') in {'Shyam', 'Vijay'}
                        key = f'receipt_draft_{request_number}'
                        st.session_state[key] = st.session_state.get('_saved_lr_receipts', {}).get(request_number, received)
                        # Replace the same status element on each tick-only rerun.
                        status_slot = columns[9].empty()
                        with actions['received']:
                            render_invoice_receipt(request_number, key, received, status_slot)
                    elif current_user in {'Sid', 'Nikhil', 'Nikhat', 'Vijay', 'Ajit', 'Nitish', 'Gopal', 'Manish', 'Ashok'}:
                        lr_received = clean_text(raw.get('LR Status')).casefold() == 'received'
                        columns[9].markdown(
                            '<span class="sr-status received">✓ LR Received</span>' if lr_received else '<span class="sr-status">◷ LR Pending</span>' if not is_expense_record else '—',
                            unsafe_allow_html=True,
                        )
                    if can_delete_visible_record and actions['delete'].button("Delete", icon=":material/delete:", key=f"delete_record_{record['request_number']}", help="Delete record", use_container_width=True):
                        confirm_record_delete(record)
                    if show_notes and not is_expense_record:
                        with actions['notes']:
                            context = '  •   '.join((row_values[3], row_values[2], row_values[7]))
                            render_trip_note_control(store, current_user, request_number, context,
                                                     request_number in noted_requests)

with records_tab:
    render_records()

@st.fragment
def render_ledger_tab(defer_results=False):
    if defer_results and not st.session_state.get('_ledger_opened'):
        st.html('<style>.st-key-ledger_open{display:none!important}</style>')
        slot = st.empty()
        with slot.container():
            st.caption('Loading Ledger…')
            with st.container(key='ledger_open'):
                opened = st.button('Load ledger', key='ledger_open_button')
        if not opened:
            return
        slot.empty()
    st.session_state['_ledger_opened'] = True
    if notice := st.session_state.pop('pending_payment_notice', None):
        st.success(notice)
    with st.container(key='pending_payments_surface'):
        render_pending_payments(current_user, normalization_rows, balance_requests, upi_requests, store)


if current_user in PENDING_PAYMENT_USERS:
    with pending_tab:
        render_ledger_tab(defer_results=remembered_tab(tab_names) not in {'Ledger', 'Pending Payments'})

@st.fragment
def render_generate_reports(defer_results=False):
    def workbook_record(row):
        return row.get("created_by") == "Vijay" and bool(unpack(row.get("dtr_data")).get("_vijay_workbook"))

    if not can_generate_reports:
        st.warning("Generate Reports is not available for your account.")
        return
    if defer_results and not st.session_state.get('_report_studio_opened'):
        st.html('<style>.st-key-report_studio_open{display:none!important}</style>')
        slot = st.empty()
        with slot.container():
            st.caption('Loading reports…')
            with st.container(key='report_studio_open'):
                opened = st.button('Load reports', key='report_studio_open_button')
        if not opened:
            return
        slot.empty()
    st.session_state['_report_studio_opened'] = True
    with st.container(key='report_studio'):
        if current_user == 'Shyam':
            st.markdown('<style>.st-key-trip_note_report_refresh{display:none!important}</style>',
                        unsafe_allow_html=True)
            st.button('Refresh DTR remarks', key='trip_note_report_refresh')
        visual_kind = st.session_state.get('report_type') or 'DTR'
        report_styles(visual_kind)
        report_heading(visual_kind, st.session_state.get('report_applied_pnl', {}).get('ownership', 'Both'))
        report_options = ["DTR"] if current_user == "Ashok" else ["DTR", "RTGS", *(["P&L"] if can_generate_pnl else [])]
        source_rows, balance_requests, upi_requests = st.session_state['_report_source']
        downloaded = st.session_state.pop('_report_refresh_source', False)
        switching_to_rtgs = (st.session_state.get('report_type') == 'RTGS'
            and st.session_state.get('_report_active_type') != 'RTGS'
            and not st.session_state.get('_report_snapshot_has_payments',False))
        if st.session_state.get('apply_report_filters') or st.session_state.get('report_apply_requested') or downloaded or switching_to_rtgs:
            # Refresh on Apply and when opening RTGS; ordinary editor changes reuse it.
            fresh_rows, balance_requests, upi_requests, _ = store.dashboard_snapshot(
                include_payments=downloaded or st.session_state.get('_report_snapshot_has_payments',False) or st.session_state.get('report_type') == 'RTGS', include_logs=False)
            source_rows = project_vijay_records(fresh_rows)
            st.session_state['_report_source'] = (source_rows, balance_requests, upi_requests)
            st.session_state['_report_snapshot_has_payments'] = downloaded or st.session_state.get('_report_snapshot_has_payments',False) or st.session_state.get('report_type') == 'RTGS'
            st.session_state['_report_refresh_metadata'] = True
        scoped_rows = scope_report_rows(current_user, source_rows)
        vehicles = sorted({canonical_vehicle_number(row.get('vehicle_number')) for row in scoped_rows if row.get('report_scope') != 'Expense'} - {''}, key=str.casefold)
        filters, submitted = render_report_filters(current_user, report_options, vehicles, rows=[r for r in scoped_rows if r.get("report_scope") != "Expense"], saved_companies=CUSTOM_COMPANIES)
        if filters is None:
            return
        start, end, report_type = filters['start'], filters['end'], filters['kind']
        st.session_state['_report_active_type'] = report_type
        pnl_ownership_filter, pnl_vehicle_filter = filters['ownership'], filters['vehicle']
        balance_report_rows = scoped_rows
        report_rows = balance_report_rows if start <= end else []
        selected_rows = [
            row for row in report_rows if start <= as_date(row.get("trip_date")) <= end
        ]
        trips = [row for row in selected_rows if row.get("report_scope") != "Expense"]
        if report_type == "P&L":
            if pnl_ownership_filter != "Vehicle No. Wise":
                trips = [row for row in trips if ownership_matches(row.get("ownership_type"), pnl_ownership_filter)]
            if pnl_vehicle_filter != "All":
                trips = [row for row in trips if canonical_vehicle_number(row.get("vehicle_number")) == pnl_vehicle_filter]
        months = {}
        if report_type == "P&L":
            expenses = link_expenses_to_trips(
                [row for row in report_rows if row.get("report_scope") == "Expense"],
                [row for row in report_rows if row.get("report_scope") != "Expense"],
            )
            if pnl_ownership_filter == "Both" and pnl_vehicle_filter == "All":
                months = historical_months(secret("PNL_MONTHLY_ACTUALS"), start, end)
            if pnl_ownership_filter in {"Own", "Outside"}:
                expenses = [
                    row for row in expenses
                    if clean_text(row.get("ownership_type")).casefold().startswith(pnl_ownership_filter.casefold())
                ]
            if pnl_vehicle_filter != "All":
                expenses = [
                    row for row in expenses
                    if canonical_vehicle_number(row.get("vehicle_number")) == pnl_vehicle_filter
                ]
            expenses = [{**row, "categories": unpack(row.get("dtr_data")).get("categories", {})} for row in expenses]
            if not months:
                expense_data = allocate_expenses_for_period(expenses, start, end)
                expenses = expense_data
        if report_type == 'P&L' and not months:
            st.caption(f"{len(trips)} trip record(s) and {len(expenses)} direct expense record(s) selected.")
        with st.container(key='report_results'):
            if report_type == "DTR":
                imported_expenses = [
                    row for row in selected_rows
                    if row.get("report_scope") == "Expense" and workbook_record(row)
                ]
                dtr_rows = trips + imported_expenses
                dtr_rows.sort(key=lambda row: (as_date(row.get("trip_date")), row.get("id") or 0), reverse=True)
                ordered_trips = list(reversed(filter_report_rows(dtr_rows, filters)))
                frame = cached_report_dtr_frame(ordered_trips, KNOWN_COMPANIES, KNOWN_LOCATIONS)
                disabled_columns = False
                if current_user == 'Shyam':
                    trip_numbers = [row['request_number'] for row in ordered_trips if row.get('report_scope') != 'Expense']
                    try:
                        remarks = store.trip_remarks(trip_numbers, current_user)
                    except SQLAlchemyError:
                        st.error("Could not load Shyam's Remarks. Refresh the report to try again.")
                        return
                    frame[SHYAM_REMARKS] = [remarks.get(row['request_number'], '') for row in ordered_trips]
                    disabled_columns = [SHYAM_REMARKS]
                title_col, search_col, download_col = st.columns([2.5,2.8,1.4],vertical_alignment="center")
                with title_col:
                    st.subheader("DTR Report")
                    st.caption(f"{len(frame)} record(s) found")
                with search_col:
                    search = st.text_input("Search DTR",placeholder="Search by Invoice No., Vehicle No., Route, Customer…",label_visibility="collapsed",key="report_dtr_search_v4",icon=":material/search:")
                display_frame = frame.rename(columns={"Compnay Name": "Company Name"})
                hidden_columns = {
                    column: None for column in ("Unloading Expense", "Case", "Jar")
                    if not display_frame[column].fillna("").ne("").any()
                }
                editor_key = dtr_editor_key(ordered_trips, start.isoformat(), end.isoformat())
                edited_display_frame = report_editor(display_frame, editor_key, 'report_dtr_grid', search,
                    disabled=disabled_columns, column_config={**hidden_columns,"Sr No.":st.column_config.NumberColumn(width=65),"Company Name":st.column_config.TextColumn(width=270),
                        "Date":st.column_config.Column(width=105),"Vehicle No.":st.column_config.TextColumn(width=125),
                        "Vehicle Type":st.column_config.TextColumn(width=100),
                        **({SHYAM_REMARKS: st.column_config.TextColumn(width=300)} if disabled_columns else {})})
                components.html(latest_rows_scroll_script(
                    "report_dtr_grid", repr([row.get("request_number") for row in ordered_trips]),
                ), height=0)
                edited_frame = edited_dtr_frame(edited_display_frame)
                if current_user == "Ashok":
                    changed_indices = changed_dtr_rows(frame, edited_frame)
                    invalid_date_rows = [
                        index + 1 for index in changed_indices
                        if parse_month_date(edited_frame.iloc[index].get("Date"), ordered_trips[index].get("trip_date")) is None
                    ]
                    if st.session_state.pop("ashok_dtr_saved_notice", None):
                        st.success("DTR changes were saved to Records.", icon="✅")
                    if invalid_date_rows:
                        st.error(
                            "Enter a valid date within each trip's original month before saving row(s): "
                            + ", ".join(str(row_number) for row_number in invalid_date_rows)
                        )
                    if st.button(
                        "Save DTR changes to Records", type="primary", key="save_ashok_dtr_changes",
                        disabled=not changed_indices or bool(invalid_date_rows),
                    ):
                        changes = []
                        expected_versions = {}
                        for index in changed_indices:
                            saved_row = ordered_trips[index]
                            if clean_text(saved_row.get("created_by")) != "Ashok":
                                continue
                            changes.append((saved_row["request_number"], dtr_record_update_values(saved_row, edited_frame.iloc[index].to_dict())))
                            expected_versions[saved_row["request_number"]] = saved_row.get("updated_at")
                        try:
                            saved_count = store.update_many(changes, "dtr_report_editor", current_user, expected_versions=expected_versions)
                        except ValueError:
                            st.error("These records changed since you opened the DTR. Refresh and review the latest records before saving. No changes were saved.")
                            st.stop()
                        st.session_state.pop(editor_key, None)
                        st.session_state["ashok_dtr_saved_notice"] = saved_count
                        st.rerun()
                with download_col, st.container(key="report_download"):
                    st.download_button("Download DTR Report", cached_dtr_excel(edited_frame), f"DTR-{start}-{end}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", icon=":material/download:", disabled=edited_frame.empty or not can_generate_reports, on_click=audit_action, args=("Downloaded DTR report", "", f"{start:%d/%m/%Y} to {end:%d/%m/%Y}"))
            elif report_type == "RTGS":
                title_col, search_col, download_col = st.columns([2.5,2.8,1.4],vertical_alignment="center")
                with title_col:
                    st.subheader("RTGS Report")
                    count_slot = st.empty()
                with st.container(key='report_tools'):
                    balance_tool, _ = st.columns([3,4],vertical_alignment='center')
                show_only_balance_payable = balance_tool.toggle(
                    "Show only Balance Payable records",
                    value=False,
                    key="rtgs_balance_payable_only",
                )
                if st.session_state.pop('_report_refresh_metadata', False) or '_report_payment_metadata' not in st.session_state:
                    st.session_state['_report_payment_metadata'] = (store.list_balance_reconciliations(), store.list_billtee_payments())
                reconciliations, billtee_requests = st.session_state['_report_payment_metadata']
                rtgs_trips = [
                    row for row in balance_report_rows
                    if row.get("report_scope") != "Expense" and not workbook_record(row)
                ]
                balance_candidates = balance_rtgs_rows(
                    rtgs_trips
                    + [reconciliation_row(r) for r in reconciliations],
                    balance_requests,
                )
                upi_candidates = upi_rtgs_rows(
                    rtgs_trips, upi_requests)
                billtee_candidates = billtee_rtgs_rows(
                    rtgs_trips, billtee_requests)
                rtgs_candidates = balance_candidates + ([] if show_only_balance_payable else billtee_candidates + upi_candidates + list(reversed([
                    {**item, "rtgs_advance": advance} for item in trips
                    if not workbook_record(item) and not is_historical_dtr_import(item)
                    and (advance := reportable_rtgs_advance(item)) > 0
                ])))
                rtgs_candidates = filter_report_rows([row for row in rtgs_candidates if start <= as_date(row.get('trip_date')) <= end], filters)
                rtgs_candidates.sort(key=lambda row: 1 if row.get('rtgs_later') else 0 if row.get('rtgs_done') else 2)
                count_slot.caption(f"{len(rtgs_candidates)} record(s) found")
                with search_col:
                    search = st.selectbox("Search RTGS", rtgs_search_options(rtgs_candidates), index=None,
                        accept_new_options=True, placeholder="Search transporter, vehicle, invoice or beneficiary…",
                        label_visibility="collapsed", key="report_rtgs_search_suggestions") or ""
                selection_frame = pd.DataFrame([
                    {
                        "Sr. No.": index + 1,
                        "Record": request_label(row) + (" · Billtee Payment" if row.get("_billtee_payment") else " · UPI Payment" if row.get("_upi_payment") else " · Balance Payment" if row.get("_balance_payment") else " · Advance"),
                        "Date": f"{as_date(row.get('trip_date')):%d/%m/%y}",
                        "Branch": clean_text(row.get('branch')),
                        "Transporter Name": canonical_transporter_name(row.get('transporter_name')),
                        "Vehicle No.": clean_text(row.get('vehicle_number')),
                        "Invoice No.": dtr_invoice_text(row.get("invoice_number")),
                        "Beneficiary": clean_text(row.get("beneficiary_name")),
                        "Account Number": clean_text(unpack(row.get("rtgs_data")).get("BENE_ACC_NO")),
                        "IFSC": clean_text(unpack(row.get("rtgs_data")).get("BENE_IFSC")),
                        "Amount": number(row.get("rtgs_advance")),
                        "Remarks": clean_text(unpack(row.get("rtgs_data")).get("REMARK")) or rtgs_remark(row),
                        "RTGS Status": "Mark for Later" if row.get("rtgs_later") else "RTGS Done" if row.get("rtgs_done") else "Pending",
                        "_request_number": row.get("request_number"),
                    }
                    for index, row in enumerate(rtgs_candidates)
                ])
                effective_rtgs_rows = []
                changed_rtgs_rows = []
                if selection_frame.empty:
                    st.info("No RTGS records are available in the selected date range.")
                    selected_request_numbers = []
                else:
                    selection_display = selection_frame.drop(columns=["_request_number"])
                    locked_rtgs_columns = [c for c in selection_display.columns if c != "RTGS Status"]
                    rtgs_editor_key = "rtgs_record_selection_" + hashlib.sha256(
                        repr([(r["request_number"], r.get("rtgs_done"), r.get("rtgs_later"), str(r.get("rtgs_data"))) for r in rtgs_candidates]).encode()
                    ).hexdigest()[:16] + "_status_only_v1"
                    edited_selection = report_editor(selection_display, rtgs_editor_key, 'report_rtgs_grid', search,
                        disabled=locked_rtgs_columns,
                        column_order=['Sr. No.','Branch','Date','Vehicle No.',
                            'Beneficiary','Account Number','IFSC','RTGS Status','Remarks'],
                        column_config={
                            "Sr. No.":st.column_config.NumberColumn(width=65),
                            "Amount":st.column_config.NumberColumn("Amount (₹)",min_value=0.0,format="₹%.2f",width=120),
                            "RTGS Status":st.column_config.SelectboxColumn("Status",options=["Pending","Mark for Later","RTGS Done"],required=True,width=110),
                            "Branch":st.column_config.TextColumn(width=100),
                            "Date":st.column_config.TextColumn(width=105),
                            "Transporter Name":st.column_config.TextColumn(width=190),
                            "Vehicle No.":st.column_config.TextColumn(width=125),
                            "Account Number":st.column_config.TextColumn(width=155),
                            "IFSC":st.column_config.TextColumn(width=130),
                            "Remarks":st.column_config.TextColumn(width=300),
                        })
                    status_count=persist_status_edits(store,rtgs_candidates,edited_selection,current_user,
                        st.session_state['_report_source'],st.session_state['_report_payment_metadata'])
                    if status_count:st.toast(f"Saved RTGS status for {status_count} record(s).")
                    effective_rtgs_rows = [dict(row) for row in rtgs_candidates]
                    selected_request_numbers = [
                        selection_frame.iloc[index]["_request_number"]
                        for index, status in enumerate(edited_selection["RTGS Status"].tolist()) if status == "Pending"
                    ]
                selected_rtgs_rows = [
                    row for row in effective_rtgs_rows if row.get("request_number") in selected_request_numbers
                ]
                rtgs_summary(effective_rtgs_rows or rtgs_candidates)
                records = []
                for row in selected_rtgs_rows:
                    data = unpack(row.get("rtgs_data"))
                    data["AMOUNT"] = data.get("AMOUNT") if data.get("AMOUNT") not in (None, "") else row.get("rtgs_advance")
                    data["BNF_NAME"] = data.get("BNF_NAME") or row.get("beneficiary_name")
                    data["REMARK"] = data.get("REMARK") or rtgs_remark(row)
                    records.append(data)
                records = normalize_rtgs_records(records, dt.date.today())
                frame = pd.DataFrame(records, columns=[*RTGS_REVIEW_COLUMNS, "_payment_kind", "_payment_id"])
                with download_col, st.container(key="report_download_rtgs"):
                    report_file = cached_rtgs_excel(frame, dt.date.today())
                    if st.button("Create RTGS Report", type="primary", icon=":material/file_download:",
                                 disabled=frame.empty or not can_generate_reports, key="create_rtgs_preview"):
                        preview_frame = edited_selection.loc[edited_selection['RTGS Status'].eq('Pending')].copy(deep=True)
                        preview_rtgs_report(preview_frame, report_file, selected_request_numbers, start, end,
                                            complete_rtgs_download)

            else:
                if months:
                    dated_trips = [{**row, "trip_date": as_date(row.get("trip_date"))} for row in trips]
                    pnl_rows = combined_branch_pnl(
                        months, start, end, dated_trips, expenses, pnl_reporting.branch_pnl_summary,
                    )
                    imported = ", ".join(f"{first:%B %Y}" for first, _ in months)
                    st.caption(f"Historical workbook totals applied where available for {imported}.")
                elif pnl_ownership_filter == "Both":
                    pnl_rows = pnl_reporting.branch_pnl_summary(trips, expense_data)
                elif pnl_ownership_filter == "Vehicle No. Wise":
                    pnl_rows = pnl_reporting.vehicle_number_pnl_summary(trips, expense_data)
                else:
                    pnl_rows = pnl_reporting.branch_vehicle_pnl_summary(trips, expense_data, pnl_ownership_filter)
                frame = pd.DataFrame(pnl_rows)
                st.subheader(f"P&L Report ({pnl_ownership_filter})")
                pnl_table(frame)
                st.download_button("Download P&L Report", cached_pnl_excel(pnl_rows, start, end), f"PNL-{start}-{end}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", disabled=not can_generate_pnl, on_click=audit_action, args=("Downloaded P&L report", "", f"{start:%d/%m/%Y} to {end:%d/%m/%Y}"))
if reports_tab is not None:
    with reports_tab:
        # This runs on full app refreshes; fragment-only report actions reuse the
        # current snapshot and do not rebuild New Entry, Records or the dashboard.
        st.session_state['_report_source'] = (normalization_rows, balance_requests, upi_requests)
        st.session_state['_report_snapshot_has_payments'] = current_user in BALANCE_PAYMENT_USERS or current_user in SPECIAL_MEMBERS
        st.session_state['_report_refresh_metadata'] = True
        render_generate_reports(defer_results=(
            not st.session_state.get('report_apply_requested') and remembered_tab(tab_names) != 'Generate Reports'
        ))

if logs_tab is not None:
    with logs_tab:
        if not is_special_member:
            st.warning("Logs are available only to special members.")
        else:
            render_logs(dashboard_logs, store)

if current_user == 'Sid' and st.session_state.pop('dashboard_pnl_jump', False):
    switch_to_reports()
