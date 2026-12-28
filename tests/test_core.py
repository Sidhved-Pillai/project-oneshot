from io import BytesIO
import datetime as dt
import json
from decimal import Decimal
import pandas as pd
from openpyxl import Workbook, load_workbook
import pytest
from sqlalchemy import event
from src.access_control import FULL_DELETE_USERS, PRIVATE_RECORD_USERS, SELF_DELETE_USERS, can_delete_record, can_view_record, can_view_trip_leaderboard, scope_report_rows
from src.excel_reader import detect_header_row
from src.column_mapping import resolve_columns, DTR_ALIASES, CONSOLIDATED_ALIASES
from src.remark_classifier import classify_remark
from src.remark_parser import normalize_vehicle, last_four, normalize_vehicle_type, parse_remark
from src.vehicle_matcher import find_vehicle, resolve_vehicle, choose_vehicle_type
from src.master_builder import build_vehicle_master, build_company_master, build_beneficiary_master
from src.dtr_generator import generate_dtr, final_review_rows, DTR_COLUMNS, FINANCIAL_COLUMNS
from src.excel_exporter import export_dtr
from src.gemini_parser import parse_with_gemini
from src.historical_suggester import HistoricalSuggester
from src.entry_finance import advance_summary, diesel_expense, financial_values
from src.entry_state import clear_entry_state, clear_expense_state, entry_state_prefix, expense_state_prefix
from src.invoice_numbers import combined_invoice_number, normalized_invoice_numbers, reconcile_sequential_invoice_series, user_invoice_duplicates, user_lr_duplicates, valid_bisleri_invoice_number, verified_bisleri_invoice_numbers
from src.number_format import format_inr, indian_number
from src.expense_periods import allocate_expenses_for_period, serialize_period
from src.expense_linking import link_expenses_to_trips
from src.pending_invoice_matcher import score_invoice_match, suggest_invoice_match
from src.current_leaderboard import branch_trip_leaderboard, current_month_leaderboard
from src.record_filters import DIRECT_EXPENSES, TRIP_RECORDS, direct_expense_headings, filter_direct_expenses, filter_record_type, filter_without_invoice_evidence, has_invoice_evidence, sort_records_by_date
from src.records_export import RECORD_EXPORT_COLUMNS, export_records_excel, records_export_rows
from src.request_store import RequestStore, engine_options, rows_to_dtr
from src.rtgs_report import RTGS_COLUMNS, export_rtgs, normalize_rtgs_records, rows_to_rtgs
from src.trip_dtr_report import OPERATIONAL_DTR_COLUMNS, edited_dtr_frame, export_operational_dtr
from src.pnl_report import BRANCH_PNL_COLUMNS, DIRECT_EXPENSE_COLUMNS, VEHICLE_NO_PNL_COLUMNS, branch_pnl_summary, branch_vehicle_pnl_summary, vehicle_number_pnl_summary, export_pnl, pnl_summary, vehicle_pnl_summary
from src.text_normalization import canonical_company, canonical_location, canonical_ownership, canonical_vehicle_capacity, plain_remark
from src.transporter_profiles import VIJAY_FREIGHT_RATES, VIJAY_TRANSPORTER_PROFILES, VIJAY_VEHICLE_TRANSPORTERS, canonical_transporter_name, resolve_vijay_vehicle_number, vijay_transporter_for_vehicle, vijay_transporter_freight, vijay_transporter_profile
from src.vehicle_normalization import canonical_vehicle_number
from src.vehicle_placer import canonical_vehicle_placer
from src.business_memory import build_business_memory, recall
from src.workflow_ai import convert_rtgs_to_dtr as workflow_convert_rtgs_to_dtr
from src.workflow_pnl import branch_vehicle_pnl_summary as workflow_branch_vehicle_pnl_summary
from src.workflow_store import RequestStore as WorkflowRequestStore
from src.records_store_v11 import RequestStore as ActiveRequestStore
from src.vijay_rtgs_backfill import BACKFILL_MARKER, vijay_missing_rtgs_updates
from src.ai_intake import DTRIntakeResult, DTRIntakeRow, UnifiedIntakeRow, _model_unavailable, _prompt, extract_intake, merge_same_trip_intake_rows, result_to_records, should_autofill_field
from src.vijay_locations import canonical_vijay_location


def vehicle_master():
    return pd.DataFrame([
        {"Vehicle No.": "MH14JL9818", "Last 4 Digits": "9818", "Vehicle Type": "10MT", "Ownership Type": "Outside Vehicle", "Transporter Name": "Vehicle Carrier", "Vehicle Status": "Active"},
        {"Vehicle No.": "MH12AB9818", "Last 4 Digits": "9818", "Vehicle Type": "12MT", "Ownership Type": "Own Vehicle", "Transporter Name": "", "Vehicle Status": "Active"},
        {"Vehicle No.": "MH04AA8172", "Last 4 Digits": "8172", "Vehicle Type": "21MT", "Ownership Type": "Outside Vehicle", "Transporter Name": "Master Carrier", "Vehicle Status": "Active"},
        {"Vehicle No.": "MH01AB0272", "Last 4 Digits": "0272", "Vehicle Type": "20MT", "Ownership Type": "Outside Vehicle", "Transporter Name": "Zero Carrier", "Vehicle Status": "Active"},
        {"Vehicle No.": "MH99XX0001", "Last 4 Digits": "0001", "Vehicle Type": "10MT", "Ownership Type": "Outside Vehicle", "Transporter Name": "", "Vehicle Status": "Inactive"},
    ])


def beneficiary_master():
    return pd.DataFrame([{"Beneficiary Account No.": "001234", "Beneficiary Name": "Demo", "Transporter Name": "Account Carrier"}])


def source(remarks):
    return pd.DataFrame({"Remark": remarks, "Beneficiary Name": ["Demo"] * len(remarks),
                         "Beneficiary Account No": ["001234"] * len(remarks)})


def test_header_detection_with_blank_rows():
    ws = Workbook().active; ws.append([]); ws.append(["report title"]); ws.append(["Remark", "Beneficiary Name"])
    assert detect_header_row(ws, ["Remark", "Beneficiary Name"]) == 3


def test_indian_currency_format_uses_lakh_and_crore_grouping():
    assert format_inr(5607194) == "₹56,07,194.00"
    assert format_inr(1902308) == "₹19,02,308.00"
    assert format_inr(123456789.5) == "₹12,34,56,789.50"
    assert format_inr(-1289.7220708446866) == "₹-1,289.72"
    assert indian_number(4509, 0) == "4,509"


def test_vijay_rtgs_backfill_updates_only_missing_known_transporter_amounts():
    records = [
        {
            "request_number": "REQ-ALTAF", "created_by": "Vijay", "report_scope": "Trip",
            "transporter_name": "Altaf", "vehicle_number": "UNKNOWN", "branch": "Andheri",
            "rtgs_advance": 0, "total_advance": 100, "balance_amount": 3000,
            "cash_advance": 100, "upi": 0, "diesel_advance": 0,
            "dtr_data": {}, "rtgs_data": {}, "notes": "Altaf trip",
        },
        {
            "request_number": "REQ-NISAR", "created_by": "Vijay", "report_scope": "Trip",
            "transporter_name": "", "vehicle_number": "MH48AG8552", "branch": "Andheri",
            "rtgs_advance": 0, "total_advance": 0, "balance_amount": 4000,
            "cash_advance": 0, "upi": 0, "diesel_advance": 0,
            "dtr_data": "{}", "rtgs_data": "{}", "notes": "Nisar trip",
        },
        {"request_number": "REQ-EXISTING", "created_by": "Vijay", "rtgs_advance": 999},
        {"request_number": "REQ-OTHER", "created_by": "Ashok", "rtgs_advance": 0, "transporter_name": "Altaf"},
    ]

    updates = dict(vijay_missing_rtgs_updates(records))

    assert set(updates) == {"REQ-ALTAF", "REQ-NISAR"}
    assert updates["REQ-ALTAF"]["rtgs_advance"] == 2254.94
    assert updates["REQ-ALTAF"]["total_advance"] == 2354.94
    assert updates["REQ-ALTAF"]["balance_amount"] == 745.06
    assert updates["REQ-ALTAF"]["payment_mode"] == "RTGS, Cash"
    assert updates["REQ-ALTAF"]["dtr_data"][BACKFILL_MARKER] is True
    assert updates["REQ-ALTAF"]["rtgs_data"]["BENE_ACC_NO"] == "60350673934"
    assert updates["REQ-NISAR"]["rtgs_advance"] == 2287.67
    assert updates["REQ-NISAR"]["transporter_name"] == "Nisar Anwar Shaikh"
    assert updates["REQ-NISAR"]["rtgs_data"]["BENE_IFSC"] == "UTIB0002168"


def test_short_vehicle_placer_login_names_are_canonicalized():
    assert canonical_vehicle_placer("Nitish") == "Nitish Jha"
    assert canonical_vehicle_placer("nitish jha") == "Nitish Jha"
    assert canonical_vehicle_placer("Ajit") == "Ajit Thakur"
    assert canonical_vehicle_placer("Manish") == "Manish Jha"
    assert canonical_vehicle_placer("Ashokbhai") == "Ashok"
    assert canonical_vehicle_placer("Ashok Bhai") == "Ashok"
    assert canonical_vehicle_placer("Nit") == "Nitish Jha"
    assert canonical_vehicle_placer("Gopal") == "Gopal"
    assert canonical_vehicle_placer("Shyam") == "Shyam"
    assert canonical_vehicle_placer("Vijay") == "Vijay"


def test_record_delete_permissions_are_owner_scoped_for_manish():
    manish_record = {"created_by": "Manish"}
    ajit_record = {"created_by": "Ajit"}
    assert can_delete_record("Sid", manish_record)
    assert can_delete_record("Sid", ajit_record)
    assert FULL_DELETE_USERS == {"Sid", "Ajit", "Shyam"}
    for owner in ("Shyam", "Nikhat", "Vijay", "Ajit", "Ashok", "Manish", "Nitish"):
        for scope in ("Expense", "Both"):
            assert can_delete_record("Shyam", {"created_by": owner, "report_scope": scope})
    assert can_delete_record("Ajit", manish_record)
    assert can_delete_record("Ajit", {"created_by": "Nikhat"})
    assert can_delete_record("Manish", manish_record)
    assert not can_delete_record("Manish", ajit_record)
    assert not can_delete_record("Nitish", manish_record)
    nitish_record = {"created_by": "Nitish"}
    assert SELF_DELETE_USERS == {"Ashok", "Manish", "Nikhat", "Nitish", "Vijay"}
    assert can_delete_record("Nitish", nitish_record)
    assert can_delete_record("Nitish", {"created_by": "Gopal", "branch": "Pune"})
    assert not can_delete_record("Nitish", ajit_record)
    assert can_view_record("Nitish", ajit_record)
    ashok_record = {"created_by": "Ashok"}
    assert can_delete_record("Ashok", ashok_record)
    assert not can_delete_record("Ashok", nitish_record)
    nikhat_record = {"created_by": "Nikhat"}
    assert can_delete_record("Nikhat", nikhat_record)
    assert not can_delete_record("Nikhat", nitish_record)
    assert can_view_record("Ashok", nitish_record)
    assert can_view_record("Manish", manish_record)
    assert not can_view_record("Manish", ajit_record)
    assert [row for row in (manish_record, ajit_record) if can_view_record("Manish", row)] == [manish_record]
    assert can_view_record("Sid", ajit_record)
    vijay_record = {"created_by": "Vijay"}
    assert PRIVATE_RECORD_USERS == {"Manish", "Vijay"}
    assert can_view_record("Vijay", vijay_record)
    assert not can_view_record("Vijay", ajit_record)
    assert can_delete_record("Vijay", vijay_record)
    assert not can_delete_record("Vijay", manish_record)


def test_trip_leaderboard_is_hidden_for_ashok_but_visible_to_ajit():
    assert not can_view_trip_leaderboard("Ashok")
    assert can_view_trip_leaderboard("Ajit")
    assert can_view_trip_leaderboard("Vijay")
    assert can_view_trip_leaderboard("Sid")


def test_ashok_reports_are_scoped_to_his_own_records():
    rows = [
        {"request_number": "A-1", "created_by": "Ashok"},
        {"request_number": "N-1", "created_by": "Nitish"},
    ]
    assert scope_report_rows("Ashok", rows) == [rows[0]]
    assert scope_report_rows("Shyam", rows) == rows


def test_records_can_be_filtered_by_type_and_sorted_by_date():
    rows = [
        {"id": 3, "trip_date": dt.date(2026, 9, 8), "report_scope": "Both"},
        {"id": 1, "trip_date": dt.date(2026, 9, 6), "report_scope": "Expense"},
        {"id": 2, "trip_date": dt.date(2026, 9, 7), "report_scope": "DTR"},
    ]
    assert [row["id"] for row in filter_record_type(rows, TRIP_RECORDS)] == [3, 2]
    assert [row["id"] for row in filter_record_type(rows, DIRECT_EXPENSES)] == [1]
    assert [row["id"] for row in sort_records_by_date(rows, "Newest first")] == [3, 2, 1]
    assert [row["id"] for row in sort_records_by_date(rows, "Oldest first")] == [1, 2, 3]


def test_newest_report_order_keeps_same_day_record_mapping_and_source_order():
    rows = [
        {"id": 10, "trip_date": "2026-10-04", "request_number": "older"},
        {"id": 12, "trip_date": "2026-10-05", "request_number": "latest"},
        {"id": 11, "trip_date": "2026-10-05", "request_number": "earlier-today"},
    ]
    ordered = sort_records_by_date(rows, "Newest first")
    assert [row["request_number"] for row in ordered] == ["latest", "earlier-today", "older"]
    assert ordered[0] is rows[1]
    assert rows[0]["request_number"] == "older"


def test_direct_expenses_can_be_filtered_by_amount_and_heading():
    rows = [
        {"id": 1, "report_scope": "Expense", "amount": 5000, "dtr_data": {"categories": {"Debit": 5000, "Rent": 0}}},
        {"id": 2, "report_scope": "Expense", "amount": 5000, "dtr_data": '{"categories": {"Rent": 5000}}'},
        {"id": 3, "report_scope": "Expense", "amount": 2000, "expense_type": "Office & General expenses"},
    ]
    assert direct_expense_headings(rows) == ["Debit", "Office & General expenses", "Rent"]
    assert [row["id"] for row in filter_direct_expenses(rows, 5000)] == [1, 2]
    assert [row["id"] for row in filter_direct_expenses(rows, heading="Rent")] == [2]
    assert [row["id"] for row in filter_direct_expenses(rows, 5000, "Debit")] == [1]


def test_vijay_transporter_profiles_fill_exact_bank_details():
    assert list(VIJAY_TRANSPORTER_PROFILES) == ["Altaf Khan Transport", "Nisar Anwar Shaikh"]
    altaf = vijay_transporter_profile("Altaf Khan Transport")
    nisar = vijay_transporter_profile("Nisar Anwar Shaikh")
    assert altaf == {
        "beneficiary_name": "Altaf Khan Transport",
        "transporter_name": "Altaf Khan Transport",
        "beneficiary_account_number": "60350673934",
        "beneficiary_ifsc_code": "MAHB0000979",
    }
    assert nisar["beneficiary_account_number"] == "917020048356986"
    assert nisar["beneficiary_ifsc_code"] == "UTIB0002168"
    assert vijay_transporter_profile("Unknown") == {}


def test_ashok_import_placeholder_is_not_a_transporter_name():
    assert canonical_transporter_name("A", "Ashok") == ""
    assert canonical_transporter_name(" A ", "ashok") == ""
    assert canonical_transporter_name("a", "Vijay") == ""


def test_vijay_revenue_dropdown_maps_to_transporter_freight():
    assert VIJAY_FREIGHT_RATES == {
        3844: 3270, 4509: 3862, 5073: 4300, 6509: 5500,
        8748: 7440, 10160: 8640, 4327: 3680,
    }
    assert vijay_transporter_freight(3844) == 3270
    assert vijay_transporter_freight("4509") == 3862
    assert vijay_transporter_freight(None) is None
    assert vijay_transporter_freight(9999) is None


def test_vijay_vehicle_numbers_map_to_transporter_profiles_after_normalization():
    assert len(VIJAY_VEHICLE_TRANSPORTERS) == 32
    assert vijay_transporter_for_vehicle("mh 04 le 8405") == "Altaf Khan Transport"
    assert vijay_transporter_for_vehicle("MH-04-EL-6824") == "Altaf Khan Transport"
    assert vijay_transporter_for_vehicle("mh 48 ag 8552") == "Nisar Anwar Shaikh"
    assert vijay_transporter_for_vehicle("MH04FJ0928") == "Nisar Anwar Shaikh"
    assert vijay_transporter_for_vehicle("MH00XX0000") == ""


def test_new_entry_revenue_is_never_evidence_autofilled():
    assert not should_autofill_field("ENTRY", "revenue")
    assert should_autofill_field("ENTRY", "company_name")
    assert should_autofill_field("DTR", "revenue")
    prompt = _prompt("ENTRY", "")
    assert "Always return revenue as null" in prompt
    assert "Never substitute a transporter" in prompt


def test_completed_entry_gets_a_fresh_widget_namespace_and_full_reset():
    assert entry_state_prefix(8) != entry_state_prefix(9)
    state = {
        "trip_8_company_name": "Previous Company",
        "trip_8_date": dt.date(2026, 9, 1),
        "trip_8_upload": b"old invoice",
        "trip_8_evidence_hash": "old hash",
        "new_entry_generation": 9,
        "authenticated_user": "Manish",
    }
    clear_entry_state(state)
    assert state == {"new_entry_generation": 9, "authenticated_user": "Manish"}


def test_completed_direct_expense_gets_a_fresh_widget_namespace_and_full_reset():
    assert expense_state_prefix(3) != expense_state_prefix(4)
    state = {
        "expense_3_beneficiary": "Previous Payee",
        "expense_3_upload": b"old receipt",
        "expense_3_category_0": 500,
        "direct_expense_generation": 4,
        "authenticated_user": "Nitish",
    }
    clear_expense_state(state)
    assert state == {"direct_expense_generation": 4, "authenticated_user": "Nitish"}


def test_duplicate_invoice_detection_is_normalized_and_owner_scoped():
    records = [
        {"request_number": "REQ-1", "created_by": "Nitish", "invoice_number": "INV-100 / INV-101", "dtr_data": '{"LR No.": "LR-101"}'},
        {"request_number": "REQ-2", "created_by": "Ajit", "invoice_number": "INV-200"},
        {"request_number": "REQ-3", "created_by": "Nitish", "invoice_number": "INV-300", "lr_number": "LR-300", "status": "Cancelled"},
    ]
    assert [row["request_number"] for row in user_invoice_duplicates(records, "Nitish", " inv - 101 ")] == ["REQ-1"]
    assert user_invoice_duplicates(records, "Nitish", "INV-200") == []
    assert user_invoice_duplicates(records, "Nitish", "INV-300") == []
    assert user_invoice_duplicates(records, "Nitish", "") == []
    assert [row["request_number"] for row in user_lr_duplicates(records, "Nitish", " lr 101 ")] == ["REQ-1"]
    assert user_lr_duplicates(records, "Nitish", "LR-300") == []
    assert user_lr_duplicates(records, "Ajit", "LR-101") == []


def test_trip_leaderboard_aggregates_branch_performance():
    rows = [
        {"branch": "Wada", "created_by": "Ajit", "revenue": 12000, "report_scope": "Both"},
        {"branch": "Wada", "created_by": "Manish", "revenue": 8000, "report_scope": "Both"},
        {"branch": "Pune", "created_by": "Nitish", "revenue": 15000, "report_scope": "Both"},
        {"branch": "Pune", "created_by": "Gopal", "revenue": 10000, "report_scope": "Both"},
        {"branch": "Wada", "revenue": 99999, "report_scope": "Expense"},
    ]
    assert branch_trip_leaderboard(rows) == [
        ("Pune", 2, 25000.0),
        ("Wada", 2, 20000.0),
    ]
    leaderboard = branch_trip_leaderboard(rows, ["Wada", "Pune", "Andheri", "Vadodara"])
    assert ("Andheri", 0, 0.0) in leaderboard
    assert ("Vadodara", 0, 0.0) in leaderboard


def test_vadodara_branch_spelling_preserves_legacy_records():
    assert branch_trip_leaderboard(
        [{"branch": "Vadodra", "revenue": 1000, "report_scope": "Both"}], ["Vadodara"]
    ) == [("Vadodara", 1, 1000.0)]


def test_current_month_leaderboard_has_total_and_excludes_deleted_expenses_and_other_months():
    rows = [
        {"trip_date": "2026-10-01", "branch": "Pune", "revenue": 100.25},
        {"trip_date": dt.date(2026, 10, 7), "branch": "Wada", "revenue": 200},
        {"trip_date": "2026-09-30", "branch": "Pune", "revenue": 900},
        {"trip_date": "2026-10-02", "branch": "Pune", "revenue": 900, "is_archived": True},
        {"trip_date": "2026-10-03", "branch": "Pune", "revenue": 900, "status": "Cancelled"},
        {"trip_date": "2026-10-04", "branch": "Pune", "revenue": 900, "report_scope": "Expense"},
        {"trip_date": "bad-date", "branch": "Pune", "revenue": 900},
    ]
    result = current_month_leaderboard(rows, dt.date(2026, 10, 7), ["Pune", "Wada"])
    assert result == [("Wada", 1, 200.0), ("Pune", 1, 100.25), ("Total", 2, 300.25)]
    assert current_month_leaderboard([], dt.date(2026, 10, 7)) == [("Total", 0, 0)]


def test_diesel_expense_is_quantity_times_rate():
    assert diesel_expense(125.5, 89.75) == Decimal("11263.625")


def test_records_without_invoice_evidence_filter_uses_metadata_only():
    rows = [
        {"id": 1, "source_filename": "invoice.jpg", "source_mime_type": "image/jpeg"},
        {"id": 2, "source_filename": "", "source_mime_type": ""},
        {"id": 3, "source_filename": None, "source_mime_type": None},
    ]
    assert has_invoice_evidence(rows[0])
    assert not has_invoice_evidence(rows[1])
    assert [row["id"] for row in filter_without_invoice_evidence(rows, True)] == [2, 3]
    assert filter_without_invoice_evidence(rows, False) == rows


def test_pending_invoice_match_prefers_unique_invoice_and_vehicle_details():
    extracted = {
        "invoice_number": "INV 7788", "lr_number": "LR 101",
        "vehicle_number": "mh 04 le 8409", "date": "09/09/2026",
        "company_name": "Saint Gobain India", "from_location": "Talegaon", "to_location": "Andheri",
    }
    candidates = [
        {
            "request_number": "REQ-1", "invoice_number": "INV-7788", "vehicle_number": "MH04LE8409",
            "trip_date": dt.date(2026, 9, 9), "company_name": "Saint Gobain India",
            "from_location": "Talegaon", "to_location": "Andheri", "dtr_data": {},
        },
        {
            "request_number": "REQ-2", "invoice_number": "INV-9999", "vehicle_number": "MH14AB1234",
            "trip_date": dt.date(2026, 9, 8), "company_name": "Other Company", "dtr_data": {},
        },
    ]
    score, reasons = score_invoice_match(extracted, candidates[0])
    suggested, confidence, reason = suggest_invoice_match(extracted, candidates)
    assert score >= 170 and "invoice or LR number" in reasons
    assert suggested["request_number"] == "REQ-1"
    assert confidence == "High" and "vehicle number" in reason


def test_pending_invoice_match_does_not_guess_between_ambiguous_records():
    extracted = {"vehicle_number": "MH04LE8409"}
    candidates = [
        {"request_number": "REQ-1", "vehicle_number": "MH04LE8409", "dtr_data": {}},
        {"request_number": "REQ-2", "vehicle_number": "MH 04 LE 8409", "dtr_data": {}},
    ]
    assert suggest_invoice_match(extracted, candidates) == (
        None, "Review", "Multiple records have similar details",
    )


def test_insurance_and_vehicle_tax_are_prorated_by_selected_pnl_period():
    annual_period = serialize_period((dt.date(2026, 1, 1), dt.date(2026, 12, 31)))
    expenses = [{
        "trip_date": dt.date(2026, 1, 1),
        "categories": {"Insurance": 36500, "Vehicle Tax": 7300, "Salary": 1200},
        "dtr_data": {"periods": {"Insurance": annual_period, "Vehicle Tax": annual_period}},
    }]
    allocated = allocate_expenses_for_period(
        expenses, dt.date(2026, 9, 1), dt.date(2026, 9, 30),
    )
    assert len(allocated) == 1
    assert allocated[0]["categories"]["Insurance"] == 3000
    assert allocated[0]["categories"]["Vehicle Tax"] == 600
    assert allocated[0]["categories"]["Salary"] == 0
    assert allocated[0]["amount"] == 3600


def test_prorated_expense_without_a_trip_still_appears_in_pnl_groupings():
    annual_period = serialize_period((dt.date(2026, 1, 1), dt.date(2026, 12, 31)))
    expense = {
        "trip_date": dt.date(2026, 1, 1), "branch": "Andheri",
        "vehicle_number": "MH 04 LE 8409", "ownership_type": "Own",
        "categories": {"Insurance": 36500},
        "dtr_data": {"periods": {"Insurance": annual_period}},
    }
    allocated = allocate_expenses_for_period([expense], dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    both = branch_pnl_summary([], allocated)
    own = branch_vehicle_pnl_summary([], allocated, "Own")
    vehicles = vehicle_number_pnl_summary([], allocated)
    assert both[0]["Branch"] == "Andheri" and both[0]["Insurance"] == 3000
    assert both[0]["Vehicle Tax"] == 0
    assert own[0]["Branch"] == "Andheri" and own[0]["Insurance"] == -3000
    assert vehicles[0]["Vehicle No."] == "MH04LE8409" and vehicles[0]["Insurance"] == 3000
    assert vehicles[0]["Vehicle Tax"] == 0


def test_column_mappings():
    assert resolve_columns(["Compnay Name", "Own/Outside Veh."], DTR_ALIASES)["Own/Outside Vehicle"] == "Own/Outside Veh."
    assert resolve_columns(["Remarks", "Beneficiary Name"], CONSOLIDATED_ALIASES)["Remark"] == "Remarks"


def test_vehicle_normalization_and_last_four():
    assert normalize_vehicle("mh 14-jl 9818") == "MH14JL9818"
    assert last_four("MH14JL9818") == "9818"
    assert canonical_vehicle_number("Mh 04-le 8409") == "MH04LE8409"


def test_operational_text_normalization_is_conservative():
    assert canonical_company("SG") == "Saint-Gobain India Private Limited"
    assert canonical_company("saint gobin") == "Saint-Gobain India Private Limited"
    assert canonical_company("saint gobain gyproc") == "Saint Gobain - Gyproc"
    assert canonical_location("talegoan") == "Talegaon"
    assert canonical_location("PUNE") == "Pune"
    assert canonical_vehicle_capacity("03 tons") == "3 MT"
    assert canonical_vehicle_capacity("10 ton") == "10 MT"
    assert canonical_vehicle_capacity("12mt") == "12 MT"
    assert canonical_ownership("Outside Vehicle") == "Outside"
    assert canonical_ownership("Own Vehicle") == "Own"
    assert plain_remark("1234", "Pune-to-Wada", "10 MT", "TA") == "1234 Pune to Wada 10 MT TA"


def test_vijay_master_converts_full_delivery_address_to_short_address():
    full = "B-Shop No 14, Sambhav Tower, Padmavati Nagar, Virar, Palghar"
    assert canonical_vijay_location(full) == "Virar W"
    assert canonical_vijay_location(
        "Vivan Neelam Print Compound Shed No 720 West Ex Highway Palghar", origin=True,
    ) == "Vasai"
    assert canonical_vijay_location("Palghar", origin=True) == "Vasai"
    assert canonical_vijay_location("Palghar") == "Palghar"
    assert canonical_vijay_location("MUMC017916 Palghar") == "Virar W"
    assert canonical_vijay_location("MUMC021442 Stonewater Resort Raigad") == "Panvel"
    assert canonical_vijay_location("MUMC021438 The Forest Club Resort Raigad") == "Panvel"


def test_trip_ai_has_separate_invoice_and_lr_fields():
    row = UnifiedIntakeRow(invoice_number="MUMCIN270000412", lr_number="LR-12")
    assert row.invoice_number == "MUMCIN270000412"
    assert row.lr_number == "LR-12"
    prompt = _prompt("ENTRY", "")
    assert "Read invoice_number" in prompt and "Read lr_number" in prompt


def test_multiple_invoice_numbers_remain_one_dtr_value():
    invoices = ["MUMCIN270034867", " MUMCIN270034866 ", "MUMCIN270034865"]
    assert normalized_invoice_numbers(invoices) == [
        "MUMCIN270034867", "MUMCIN270034866", "MUMCIN270034865",
    ]
    assert combined_invoice_number(invoices) == (
        "MUMCIN270034867 / MUMCIN270034866 / MUMCIN270034865"
    )
    assert "invoice_numbers" in _prompt("ENTRY", "")


def test_per_image_trip_results_merge_every_invoice_number():
    rows = [
        UnifiedIntakeRow(
            invoice_number="MUMCIN270049475", date="2026-08-08",
            vehicle_number="MH04LE8403", from_location="Palghar", to_location="Palghar",
            delivery_customer_code="MUMC017916",
            delivery_address="B-Shop No 14 Sambhav Tower Padmavati Nagar Agashi Road Palghar",
        ),
        UnifiedIntakeRow(
            invoice_number="MUMCIN270049474", date="2026-08-08",
            vehicle_number="MH04LE8403", from_location="Palghar", to_location="Vasai",
        ),
    ]
    merged = merge_same_trip_intake_rows(rows)
    assert merged.invoice_numbers == ["MUMCIN270049475", "MUMCIN270049474"]
    assert merged.invoice_number == "MUMCIN270049475"
    assert merged.vehicle_number == "MH04LE8403"
    assert merged.delivery_customer_code == "MUMC017916"


def test_sequential_invoice_series_repairs_only_with_clear_history():
    misread = ["MUMCIN270062148", "MUMCIN270052149"]
    known = ["MUMCIN270052141", "MUMCIN270052142 / MUMCIN270052143"]
    assert reconcile_sequential_invoice_series(misread, known) == [
        "MUMCIN270052148", "MUMCIN270052149",
    ]
    assert reconcile_sequential_invoice_series(misread, []) is None
    assert reconcile_sequential_invoice_series(
        ["MUMCIN270052148", "MUMCIN270052149"], [],
    ) == ["MUMCIN270052148", "MUMCIN270052149"]


def test_bisleri_invoice_validation_rejects_dates_and_other_document_ids():
    assert valid_bisleri_invoice_number("MUMCIN270054834") == "MUMCIN270054834"
    assert valid_bisleri_invoice_number(" mumcin270054834 ") == "MUMCIN270054834"
    assert valid_bisleri_invoice_number("27-04-2026") == ""
    assert valid_bisleri_invoice_number("MUMC002700") == ""
    assert verified_bisleri_invoice_numbers([
        "27-04-2026", "MUMCIN270054834", "ACK-122634164886506",
    ]) == ["MUMCIN270054834"]


def test_vijay_vehicle_last_four_resolves_full_vehicle_and_transporter():
    assert resolve_vijay_vehicle_number("8412") == "MH04LE8412"
    assert vijay_transporter_for_vehicle("8412") == "Altaf Khan Transport"
    assert resolve_vijay_vehicle_number("3997") == "MH04HD3997"
    assert vijay_transporter_for_vehicle("3997") == "Nisar Anwar Shaikh"
    assert resolve_vijay_vehicle_number("9999") == "9999"


def test_duplicate_suffix_and_inactive_filtering():
    assert len(find_vehicle("9818", vehicle_master())) == 2
    assert find_vehicle("0001", vehicle_master()) == []


def test_unique_suffix_resolves_to_full_vehicle_and_master_fields():
    number, match, choices = resolve_vehicle(["0272"], vehicle_master())
    assert number == "MH01AB0272" and match["Vehicle Type"] == "20MT" and choices == ["MH01AB0272"]


def test_full_registration_normalizes_and_matches_directly():
    number, match, choices = resolve_vehicle(["mh 04-aa 8172"], vehicle_master())
    assert number == "MH04AA8172" and match["Ownership Type"] == "Outside Vehicle"


def test_unmatched_suffix_remains_unresolved_and_leading_zero_survives():
    number, match, choices = resolve_vehicle(["0099"], vehicle_master())
    assert number == "0099" and not match and choices == []


def test_multiple_identifiers_preserved_without_automatic_choice():
    parsed = parse_remark("6789 7890 Shriwal to Bhiwandi 12MT 29 30 07 2026 TA")
    assert parsed["vehicle_identifiers"] == ["6789", "7890"] and parsed["vehicle_identifier"] == ""


def test_vehicle_conflicts_are_not_silently_resolved():
    a = pd.DataFrame({"Vehicle No.":["MH14JL9818"],"Vehicle Type":["10MT"],"Own/Outside Veh.":["Outside Vehicle"],"Transporter Name":["A"]})
    b = a.copy(); b.loc[0,"Vehicle Type"] = "12MT"
    master, conflicts = build_vehicle_master([a,b])
    assert master.iloc[0]["Vehicle Type"] == "" and len(conflicts) == 1


@pytest.mark.parametrize("remark,master,expected,conflict", [
    ("25MT", "", "25 MT", False), ("", "21MT", "21 MT", False),
    ("25MT", "25MT", "25 MT", False), ("25MT", "21MT", "25 MT", True),
])
def test_vehicle_type_precedence(remark, master, expected, conflict):
    assert choose_vehicle_type(remark, master) == (expected, conflict)


def test_company_branch_deduplication():
    df = pd.DataFrame({"Compnay Name":["SG","SG"],"Branch":["Pune","Pune"]})
    assert len(build_company_master([df])) == 1


def test_beneficiary_accounts_preserved_as_strings():
    df = pd.DataFrame({"Beneficiary Account No":["001234","001234"],"Beneficiary Name":["Demo","Demo"]})
    master, _ = build_beneficiary_master(df)
    assert master.iloc[0]["Beneficiary Account No."] == "001234" and len(master) == 1


def test_salary_is_confirmed_non_trip_and_number_not_vehicle():
    result = classify_remark("Driver Salary for June 2026 8595 Laxman", ["8595"])
    assert (result.classification, result.reason) == ("Confirmed Non-trip", "Driver Salary")
    assert parse_remark("Driver Salary for June 2026 8595 Laxman")["vehicle_identifiers"] == []


@pytest.mark.parametrize("remark,expected", [
    ("7348 Wagholi to Kamshet 07 08 2026 TA", "Confirmed Trip"),
    ("9416 Jhagadia to Indore 09MT 31 07 2026 TA", "Confirmed Trip"),
    ("6765 Talegaon to Pimpri 30 07 2026 TA", "Confirmed Trip"),
    ("6305 Bhiwandi to Pune Balance Payment 2LR TP", "Potential Trip"),
    ("9818 29 07 2026 to 31 07 2026 3Trp TA", "Potential Trip"),
    ("4094 25 07 2026 to 28 07 2026 2Trp TA", "Potential Trip"),
    ("Balance Payment as per ledger TP", "Potential Trip"),
    ("Amount paid as Transporter Payment Thru UPI", "Potential Trip"),
    ("Vasai Local Transporter Payment", "Potential Trip"),
])
def test_classification_regressions(remark, expected):
    assert classify_remark(remark).classification == expected


@pytest.mark.parametrize("remark,vehicle,origin,destination,kind,date", [
    ("7348 Wagholi to Kamshet 07 08 2026 TA", "7348", "Wagholi", "Kamshet", "", "07-08-2026"),
    ("9416 Jhagadia to Indore 09MT 31 07 2026 TA", "9416", "Jhagadia", "Indore", "9 MT", "31-07-2026"),
    ("6765 Talegaon to Pimpri 30 07 2026 TA", "6765", "Talegaon", "Pimpri", "", "30-07-2026"),
    ("6305 Bhiwandi to Pune Balance Payment 2LR TP", "6305", "Bhiwandi", "Pune", "", None),
    ("3946 Talegaon to Hinjewadi 5k card diesal 25MT 26 07 2026 TA", "3946", "Talegaon", "Hinjewadi", "25 MT", "26-07-2026"),
    ("0272 Wagholi to Kamshet 20MT 27 07 2026 TA", "0272", "Wagholi", "Kamshet", "20 MT", "27-07-2026"),
])
def test_actual_style_route_parsing(remark, vehicle, origin, destination, kind, date):
    parsed = parse_remark(remark)
    assert parsed["vehicle_identifiers"] == [vehicle]
    assert parsed["from_location"] == origin and parsed["to_location"] == destination
    assert parsed["vehicle_type"] == kind
    assert (parsed["date"].strftime("%d-%m-%Y") if parsed["date"] is not None else None) == date


def test_unusual_adjacent_days_best_effort():
    parsed = parse_remark("6789 7890 Shriwal to Bhiwandi 12MT 29 30 07 2026 TA")
    assert parsed["from_location"] == "Shriwal" and parsed["to_location"] == "Bhiwandi"
    assert parsed["vehicle_type"] == "12 MT" and parsed["date"].strftime("%d-%m-%Y") == "30-07-2026"


@pytest.mark.parametrize("value", ["30 07 2026", "30/07/2026", "30.07.26"])
def test_all_supported_remark_date_formats(value):
    assert parse_remark(f"9818 Pune to Mumbai 10MT {value} TA")["date"].strftime("%d-%m-%Y") == "30-07-2026"


def test_pipe_format_extracts_company_and_fields():
    parsed = parse_remark("9818 | SG | Talegaon to Bhiwandi | 10MT | 30 07 2026 | INV 0012345 | TA")
    assert parsed["vehicle_identifiers"] == ["9818"]
    assert parsed["company_name"] == "SG" and parsed["from_location"] == "Talegaon" and parsed["to_location"] == "Bhiwandi"
    assert parsed["vehicle_type"] == "10 MT" and parsed["date"].strftime("%d-%m-%Y") == "30-07-2026"
    assert parsed["invoice_number"] == "0012345"


@pytest.mark.parametrize("remark,date", [
    ("9818 29 07 2026 to 31 07 2026 3Trp TA", "31-07-2026"),
    ("4094 25 07 2026 to 28 07 2026 2Trp TA", "28-07-2026"),
])
def test_date_range_uses_end_date_one_row(remark, date):
    confirmed, potential, _ = generate_dtr(source([remark]), vehicle_master(), beneficiary_master())
    assert confirmed.empty and len(potential) == 1
    assert potential.iloc[0]["Date"].strftime("%d-%m-%Y") == date
    assert potential.iloc[0]["From"] == "" and potential.iloc[0]["To"] == ""


@pytest.mark.parametrize("marker", ["INV", "Invoice", "Invoice No", "Bill No"])
def test_invoice_markers_and_leading_zero(marker):
    assert parse_remark(f"1234 Pune to Mumbai 10MT {marker} 00127")["invoice_number"] == "00127"


def test_generator_account_priority_and_remark_type_conflict():
    confirmed, potential, non_trip = generate_dtr(source(["8172 Jhagadia to Indore 25MT 31 07 2026 TA"]), vehicle_master(), beneficiary_master())
    row = confirmed.iloc[0]
    assert row["Vehicle No."] == "MH04AA8172" and row["Vehicle Type"] == "25 MT" and bool(row["_needs_review"]) and bool(row["_type_conflict"])
    assert row["Transporter Name"] == "Account Carrier"


def test_beneficiary_always_comes_from_uploaded_report_without_master():
    empty_beneficiaries = pd.DataFrame(columns=["Beneficiary Account No.", "Beneficiary Name", "Transporter Name"])
    confirmed, _, _ = generate_dtr(source(["7348 Wagholi to Kamshet 10MT 07 08 2026 TA"]), vehicle_master(), empty_beneficiaries)
    assert confirmed.iloc[0]["Benificiary Name"] == "Demo" and confirmed.iloc[0]["Transporter Name"] == ""


def test_payment_date_never_fills_missing_remark_date():
    frame = source(["7348 Wagholi to Kamshet 10MT TA"])
    frame["Pymt_Date"] = ["30-07-2026"]
    confirmed, _, _ = generate_dtr(frame, vehicle_master(), beneficiary_master())
    assert pd.isna(confirmed.iloc[0]["Date"])


def test_historical_suggestions_are_conservative_and_explicit_company_wins():
    suggester = HistoricalSuggester({
        "routes": {"jhagadia|indore": {"company": "SG", "branch": "Vadodara"}},
        "route_companies": {"talegaon|bhiwandi|sg": {"branch": "Pune"}},
    })
    assert suggester.suggest("Jhagadia", "Indore") == ("SG", "Vadodara")
    assert suggester.suggest("Talegaon", "Bhiwandi", "SG") == ("SG", "Pune")
    assert suggester.suggest("New", "Route") == ("", "")


def test_every_input_is_accounted_for_and_potential_not_auto_included():
    remarks = ["7348 Wagholi to Kamshet 07 08 2026 TA", "Balance Payment as per ledger TP", "Driver Salary for June 2026 8595 Laxman"]
    confirmed, potential, non_trip = generate_dtr(source(remarks), vehicle_master(), beneficiary_master())
    assert len(confirmed) + len(potential) + len(non_trip) == len(remarks)
    assert not potential.iloc[0]["Include in DTR"]
    assert len(final_review_rows(confirmed, potential)) == 1
    potential.loc[:, "Include in DTR"] = True
    assert len(final_review_rows(confirmed, potential)) == 2


def test_exact_columns_blank_financials_and_export_date_format_width():
    frame = pd.DataFrame([{**{c:"" for c in DTR_COLUMNS}, "Sr No.":1, "Date":pd.Timestamp("2026-07-30"),
                           "Vehicle No.":"MH01AB0272", "Invoice No.":"00127", "Revenue":"999"}])
    data = export_dtr(frame); ws = load_workbook(BytesIO(data))["DTR"]
    assert [c.value for c in ws[1]] == DTR_COLUMNS and ws.freeze_panes == "A2" and ws.auto_filter.ref
    assert isinstance(ws["D2"].value, (dt.datetime, dt.date)) and ws["D2"].number_format == "dd-mm-yyyy"
    assert 13 <= ws.column_dimensions["D"].width <= 15
    assert ws["E2"].number_format == "@" and ws["I2"].number_format == "@" and ws["I2"].value == "00127"
    assert all(ws.cell(2, DTR_COLUMNS.index(c)+1).value is None for c in FINANCIAL_COLUMNS)
    assert ws.max_column == 22


def test_missing_required_column():
    with pytest.raises(ValueError, match="Missing required"):
        generate_dtr(pd.DataFrame({"Remark":["trip"]}), vehicle_master(), beneficiary_master())


def test_cloud_database_engine_waits_are_bounded():
    cloud = engine_options("postgresql+psycopg://example.invalid/app")
    assert cloud["pool_timeout"] == 10
    assert cloud["connect_args"]["connect_timeout"] == 10
    assert "statement_timeout=30000" in cloud["connect_args"]["options"]
    assert "lock_timeout=5000" in cloud["connect_args"]["options"]
    assert engine_options("sqlite:///local.db")["connect_args"] == {"check_same_thread": False}


def test_gemini_unavailable(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert parse_with_gemini("ambiguous") is None


def test_financial_mapping_and_persistent_request_roundtrip(tmp_path):
    finance = financial_values("Trip Advance", "UPI", 1250, 12.5)
    assert finance["upi"] == 1250 and finance["total_advance"] == 1250
    store = RequestStore(f"sqlite:///{tmp_path / 'requests.db'}")
    number = store.create({
        "trip_date": dt.date(2026, 8, 3), "vehicle_number": "MH14JL9818",
        "invoice_number": "INV-7", "company_name": "Demo Co", "expense_type": "Trip Advance",
        "amount": 1250, "payment_mode": "UPI", **finance, "status": "Submitted",
        "source_filename": "proof.jpg", "source_mime_type": "image/jpeg", "source_image": b"proof",
    })
    assert number.startswith("REQ-202608-")
    reopened = RequestStore(f"sqlite:///{tmp_path / 'requests.db'}")
    rows = reopened.list(dt.date(2026, 8, 1), dt.date(2026, 8, 31))
    assert len(rows) == 1 and "source_image" not in rows[0]
    assert reopened.get_evidence(number) == {
        "source_filename": "proof.jpg", "source_mime_type": "image/jpeg", "source_image": b"proof",
    }
    dtr = rows_to_dtr(rows)
    assert dtr.iloc[0]["UPI"] == 1250 and dtr.iloc[0]["Invoice No."] == "INV-7"


def test_filtered_records_excel_contains_complete_trip_and_expense_fields():
    records = [{
        "request_number": "REQ-1", "report_scope": "Both", "trip_date": dt.date(2026, 4, 27),
        "status": "Submitted", "created_by": "Vijay", "branch": "Andheri",
        "company_name": "Bisleri International Private Limited", "vehicle_number": "MH04HY7998",
        "vehicle_type": "9 MT", "ownership_type": "Outside Vehicle", "from_location": "Bhiwandi",
        "to_location": "Panvel", "invoice_number": "MUMCIN270008058 / MUMCIN270008059",
        "beneficiary_name": "Altaf Khan Transport", "transporter_name": "Altaf Khan Transport",
        "revenue": 4509, "transporter_freight": 3862, "rtgs_advance": 1000,
        "cash_advance": 0, "upi": 100, "diesel_advance": 200, "diesel_quantity": 2,
        "total_advance": 1300, "balance_amount": 2562, "payment": 0,
        "payment_mode": "RTGS, UPI, Diesel", "notes": "7998 Bhiwandi to Panvel",
        "source_filename": "invoice.jpg",
        "dtr_data": json.dumps({
            "LR No.": "LR-1", "Invoice No.": "MUMCIN270008058 / MUMCIN270008059",
            "Veh Placed by": "Ashokbhai", "Diesel Rate": 100, "Toll Expense": 50,
            "Repairs & Maintenance": 25, "Repair Reason": "Tyre", "Billtee": 10,
            "Diesel Pump Name": "Pump", "Card Name": "Card",
        }),
        "rtgs_data": json.dumps({"BENE_ACC_NO": "60350673934", "BENE_IFSC": "MAHB0000979"}),
    }]
    exported = records_export_rows(records)
    assert list(exported[0]) == RECORD_EXPORT_COLUMNS
    assert exported[0]["To"] == "Panvel"
    assert exported[0]["Own / Outside"] == "Outside"
    assert exported[0]["Vehicle Placed By"] == "Ashok"
    assert exported[0]["Invoice Number"] == "MUMCIN270008058 / MUMCIN270008059"
    assert exported[0]["Account Number"] == "60350673934"
    workbook = load_workbook(BytesIO(export_records_excel(records)))
    assert [cell.value for cell in workbook["Records"][1]] == RECORD_EXPORT_COLUMNS
    assert workbook["Records"].freeze_panes == "A2"


def test_nikhat_debit_is_included_in_records_export():
    exported = records_export_rows([{
        "request_number": "REQ-DEBIT", "report_scope": "Expense",
        "trip_date": dt.date(2026, 9, 28), "created_by": "Nikhat",
        "amount": 1500, "dtr_data": json.dumps({"categories": {"Debit": 1500}}),
    }])[0]
    assert "Debit" in RECORD_EXPORT_COLUMNS
    assert exported["Debit"] == 1500


def test_direct_expense_excel_includes_every_row_amount_invoice_and_categories():
    records = [{
        "request_number": f"EXP-{index}", "report_scope": "Expense",
        "amount": 1500.50, "invoice_number": "INV-123", "expense_type": "Debit",
        "dtr_data": {"categories": {"Debit": 1500.50}},
    } for index in range(55)]
    workbook = load_workbook(BytesIO(export_records_excel(records, direct_expenses=True)))
    sheet = workbook["Records"]
    headers = [cell.value for cell in sheet[1]]
    assert sheet.max_row == 56
    for name, value in [("Amount", 1500.50), ("Expense Heading", "Debit")]:
        assert sheet.cell(2, headers.index(name) + 1).value == value
    assert sheet.cell(2, headers.index("Amount") + 1).number_format == '#,##0.00'


def test_expense_invoice_links_to_the_matching_trip_for_pnl_dimensions():
    trips = [{
        "request_number": "REQ-TRIP", "invoice_number": "INV-123 / INV-124",
        "branch": "Pune", "vehicle_number": "MH14AB1234", "vehicle_type": "10 MT",
        "ownership_type": "Own",
    }]
    expenses = [{"request_number": "REQ-EXP", "invoice_number": "inv 123", "branch": "Andheri"}]
    linked = link_expenses_to_trips(expenses, trips)
    assert linked[0]["linked_trip_request_number"] == "REQ-TRIP"
    assert linked[0]["branch"] == "Pune"
    assert linked[0]["vehicle_number"] == "MH14AB1234"
    assert linked[0]["ownership_type"] == "Own"


def test_pending_invoice_attachment_never_overwrites_existing_evidence(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'pending-invoice.db'}")
    number = store.create({
        "trip_date": dt.date(2026, 9, 9), "vehicle_number": "MH04LE8409",
        "created_by": "Vijay", "branch": "Andheri",
    })
    assert store.attach_evidence(number, "first.jpg", "image/jpeg", b"first", edited_by="Vijay")
    assert not store.attach_evidence(number, "second.jpg", "image/jpeg", b"second", edited_by="Vijay")
    assert store.get_evidence(number) == {
        "source_filename": "first.jpg", "source_mime_type": "image/jpeg", "source_image": b"first",
    }
    listed = store.get(number)
    assert listed["source_filename"] == "first.jpg" and "source_image" not in listed


def test_explicit_record_edit_can_replace_evidence_without_affecting_metadata(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'replace-evidence.db'}")
    number = store.create({
        "trip_date": dt.date(2026, 9, 9), "vehicle_number": "MH04LE8409",
        "company_name": "Saint Gobain", "source_filename": "old.jpg",
        "source_mime_type": "image/jpeg", "source_image": b"old",
    })
    store.update(number, {
        "company_name": "Saint Gobain Updated", "source_filename": "new.pdf",
        "source_mime_type": "application/pdf", "source_image": b"new",
    }, "records_tab", "Sid")
    assert store.get(number)["company_name"] == "Saint Gobain Updated"
    assert store.get_evidence(number) == {
        "source_filename": "new.pdf", "source_mime_type": "application/pdf", "source_image": b"new",
    }


def test_record_listing_never_selects_or_returns_evidence_bytes(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'lightweight-list.db'}")
    evidence = b"invoice" * 750_000
    number = store.create({
        "trip_date": dt.date(2026, 9, 3), "vehicle_number": "MH01AA0001",
        "source_filename": "large-invoice.pdf", "source_mime_type": "application/pdf",
        "source_image": evidence,
    })
    statements = []

    def capture_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(store.engine, "before_cursor_execute", capture_statement)
    try:
        listed = store.list()
    finally:
        event.remove(store.engine, "before_cursor_execute", capture_statement)

    assert len(listed) == 1
    assert "source_image" not in listed[0]
    assert all("source_image" not in statement.lower() for statement in statements)
    assert store.get_evidence(number)["source_image"] == evidence


def test_evidence_is_scoped_to_one_record_and_missing_evidence_is_safe(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'evidence.db'}")
    first = store.create({
        "trip_date": dt.date(2026, 9, 3), "vehicle_number": "MH01AA0001",
        "source_filename": "first.jpg", "source_mime_type": "image/jpeg", "source_image": b"first",
    })
    second = store.create({
        "trip_date": dt.date(2026, 9, 3), "vehicle_number": "MH01AA0002",
        "source_filename": "", "source_mime_type": "", "source_image": None,
    })
    statements = []

    def capture_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(store.engine, "before_cursor_execute", capture_statement)
    try:
        evidence = store.get_evidence(first)
    finally:
        event.remove(store.engine, "before_cursor_execute", capture_statement)

    assert evidence == {
        "source_filename": "first.jpg", "source_mime_type": "image/jpeg", "source_image": b"first",
    }
    assert len(statements) == 1
    assert "source_image" in statements[0].lower() and "request_number" in statements[0].lower()
    assert store.get_evidence(second) == {
        "source_filename": "", "source_mime_type": "", "source_image": None,
    }
    assert store.get_evidence("REQ-DOES-NOT-EXIST") is None


def test_metadata_update_preserves_existing_evidence_and_revision_excludes_it(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'preserve-evidence.db'}")
    number = store.create({
        "trip_date": dt.date(2026, 9, 3), "vehicle_number": "MH01AA0001", "branch": "Pune",
        "source_filename": "invoice.pdf", "source_mime_type": "application/pdf", "source_image": b"original",
    })
    store.update(number, {"branch": "Wada"}, "records_tab", "Sid")

    assert store.get(number)["branch"] == "Wada"
    assert "source_image" not in store.get(number)
    assert store.get_evidence(number)["source_image"] == b"original"
    with store.engine.connect() as conn:
        snapshots = conn.exec_driver_sql(
            "SELECT snapshot FROM record_revisions WHERE request_number = ?", (number,)
        ).scalars().all()
    assert snapshots and all("source_image" not in snapshot for snapshot in snapshots)


def test_batch_metadata_listing_does_not_load_payloads(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'attachment-metadata.db'}")
    batch_id = store.create_batch("DTR", "Sid", "", [
        {"filename": "invoice.pdf", "mime_type": "application/pdf", "data": b"large-payload"},
    ])
    metadata_rows = store.list_attachment_metadata(batch_id)
    assert metadata_rows[0]["filename"] == "invoice.pdf"
    assert "payload" not in metadata_rows[0]


def test_duplicate_lookup_is_unchanged_and_never_selects_evidence(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'duplicate-query.db'}")
    trip_date = dt.date(2026, 9, 3)
    number = store.create({
        "trip_date": trip_date, "vehicle_number": "MH01AA0001", "invoice_number": "INV-42",
        "amount": 1200, "source_image": b"large-evidence" * 100_000,
    })
    statements = []

    def capture_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(store.engine, "before_cursor_execute", capture_statement)
    try:
        duplicate = store.find_duplicate(trip_date, "MH01AA0001", "INV-42", 1200)
    finally:
        event.remove(store.engine, "before_cursor_execute", capture_statement)

    assert duplicate == number
    assert statements and all("source_image" not in statement.lower() for statement in statements)


def test_advance_summary_uses_all_modes_and_preserves_overpayment():
    normal = advance_summary(38000, 18000, 2000, 3000, 1000)
    assert normal["total_advance"] == 24000
    assert normal["balance_payable"] == 14000
    with_billtee = advance_summary(38000, 18000, 2000, 3000, 1000, 1000)
    assert with_billtee["total_advance"] == 25000
    assert with_billtee["balance_payable"] == 13000
    overpaid = advance_summary(20000, 18000, 3000)
    assert overpaid["total_advance"] == 21000
    assert overpaid["balance_payable"] == -1000


def test_archive_hides_without_deleting(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'archive.db'}")
    store.create({"trip_date": dt.date(2026, 7, 1), "vehicle_number": "MH01AA0001"})
    assert store.archive_before(dt.date(2026, 8, 1)) == 1
    assert store.list() == []
    assert len(store.list(include_archived=True)) == 1


def test_rtgs_roundtrip_filter_and_exact_export_columns(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'rtgs.db'}")
    store.create({
        "report_scope": "RTGS", "trip_date": dt.date(2026, 8, 4), "vehicle_number": "",
        "beneficiary_name": "Demo Beneficiary", "amount": 4500, "status": "Verified",
        "rtgs_data": {"Pymt_Mode": "NEFT", "Beneficiary Account No": "001234",
                      "Bene_IFSC_Code": "DEMO0001234", "Remark": "Office expense",
                      "Pymt_Date": dt.date(2026, 8, 4)},
    })
    assert store.list(report_kind="DTR") == []
    rows = store.list(report_kind="RTGS")
    frame = rows_to_rtgs(rows)
    assert list(frame.columns) == RTGS_COLUMNS
    assert frame.iloc[0]["BNF_NAME"] == "Demo Beneficiary"
    assert frame.iloc[0]["BENE_ACC_NO"] == "001234"
    import xlrd
    ws = xlrd.open_workbook(file_contents=export_rtgs(frame), formatting_info=True).sheet_by_name("Sheet1")
    assert ws.row_values(0) == RTGS_COLUMNS
    assert ws.cell_value(1, 4) == "001234"


def test_rtgs_export_reuses_styles_when_selecting_many_records():
    frame = pd.DataFrame([
        {
            "BNF_NAME": f"Beneficiary {index}", "BENE_ACC_NO": str(100000 + index),
            "BENE_IFSC": "HDFC0001234", "AMOUNT": 1000 + index,
            "REMARK": f"Trip {index}", "Origin Area": "Pune",
        }
        for index in range(300)
    ])
    payload = export_rtgs(frame, dt.date(2026, 9, 28))
    assert payload.startswith(bytes.fromhex("D0CF11E0"))


def test_rtgs_business_rules_preserve_trips_and_select_email_and_mode():
    rows = [{"BNF_NAME": "Demo & Co.", "BENE_ACC_NO": "00-123", "BENE_IFSC": "ICIC0000258",
             "AMOUNT": 4500, "Transporter Freight": 6000,
             "REMARK": f"7872 Talegaon to Pune 10MT 0{day} 08 2026 TA"} for day in (2, 3)]
    result = normalize_rtgs_records(rows, dt.date(2026, 8, 8))
    assert len(result) == 2
    assert [r["AMOUNT"] for r in result] == [4500, 4500]
    assert result[0]["Transporter Freight"] == 6000
    assert result[0]["REMARK"] == "7872 Talegaon to Pune 10MT 02 08 2026 TA"
    assert result[0]["PYMT_MODE"] == "FT" and result[0]["EMAIL_ID"] == "jhanitish942@gmail.com"
    assert result[0]["MOBILE_NUM"] == "9028703567"
    assert result[0]["BNF_NAME"] == "Demo Co" and result[0]["BENE_ACC_NO"] == "00123"


def test_both_scope_appears_in_both_reports(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'both.db'}")
    store.create({"report_scope": "Both", "trip_date": dt.date(2026, 8, 4),
                  "vehicle_number": "MH01AA0001", "rtgs_data": {"Remark": "Trip advance"}})
    assert len(store.list(report_kind="DTR")) == 1
    assert len(store.list(report_kind="RTGS")) == 1


def test_store_list_accepts_report_kind_after_interface_upgrade(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'interface.db'}")
    assert store.list(report_kind="DTR") == []


def test_ai_dtr_result_maps_to_review_columns_without_inventing_values():
    result = DTRIntakeResult(rows=[DTRIntakeRow(
        date="2026-08-04", vehicle_number="MH14JL9818", lr_number="00127",
        diesel_quantity=None, review_notes="Freight is not visible",
    )])
    record = result_to_records("DTR", result)[0]
    assert record["Vehicle No."] == "MH14JL9818"
    assert record["LR No."] == "00127"
    assert record["Diesel Qty"] is None
    assert record["Review Notes"] == "Freight is not visible"


def test_intake_batch_keeps_multiple_source_files(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'batch.db'}")
    batch_id = store.create_batch("DTR", "Shyam", "Two trips", [
        {"filename": "one.jpg", "mime_type": "image/jpeg", "data": b"one"},
        {"filename": "two.pdf", "mime_type": "application/pdf", "data": b"two"},
    ])
    attachments = store.get_attachments(batch_id)
    assert [item["filename"] for item in attachments] == ["one.jpg", "two.pdf"]
    assert [item["payload"] for item in attachments] == [b"one", b"two"]


def test_batch_rows_are_created_together(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'many.db'}")
    numbers = store.create_many([
        {"trip_date": dt.date(2026, 8, 4), "vehicle_number": "MH01AA0001"},
        {"trip_date": dt.date(2026, 8, 4), "vehicle_number": "MH01AA0002"},
    ])
    assert len(numbers) == 2 and len(set(numbers)) == 2
    assert len(store.list()) == 2


def test_specialized_prompts_encode_real_whatsapp_workflow():
    dtr_prompt = _prompt("DTR", "two trips")
    rtgs_prompt = _prompt("RTGS", "one combined transfer")
    assert "separate DTR rows" in dtr_prompt
    assert "batch-total check" in dtr_prompt
    assert "Group consecutive trip blocks" in rtgs_prompt
    assert "photo-then-message sequence" in rtgs_prompt
    assert "belongs in rtgs_advance" in dtr_prompt
    assert "MICR" in dtr_prompt and "UPI QR requires verification" in rtgs_prompt


def test_only_model_availability_errors_trigger_fallback():
    assert _model_unavailable(Exception("404 NOT_FOUND: model is no longer available"))
    assert not _model_unavailable(Exception("429 RESOURCE_EXHAUSTED: quota exceeded"))
    assert not _model_unavailable(Exception("401 UNAUTHENTICATED: invalid API key"))


def test_ai_extraction_ignores_unapproved_expensive_model_override(monkeypatch):
    from google import genai

    calls = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            calls.append(model)
            return type("Response", (), {"text": '{"rows": [], "summary": "No rows"}'})()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(genai, "Client", FakeClient)
    result, model = extract_intake("test-key", "RTGS", "test prompt", [], model="retired-model")
    assert result.summary == "No rows"
    assert model == "gemini-3.1-flash-lite"
    assert calls == ["gemini-3.1-flash-lite"]


def test_ai_extraction_uses_only_flash_lite_fallback(monkeypatch):
    from google import genai

    calls = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            calls.append(model)
            if model == "gemini-3.1-flash-lite":
                raise Exception("404 NOT_FOUND: model is unavailable")
            assert config.thinking_config.thinking_budget == 0
            assert str(config.media_resolution).endswith("MEDIA_RESOLUTION_MEDIUM")
            return type("Response", (), {"text": '{"rows": [], "summary": "Fallback"}'})()

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(genai, "Client", FakeClient)
    result, model = extract_intake("test-key", "RTGS", "test prompt", [])
    assert result.summary == "Fallback"
    assert model == "gemini-2.5-flash-lite"
    assert calls == ["gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]


def test_batch_sync_retains_removed_rows_as_cancelled(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'sync.db'}")
    batch_id = store.create_batch("RTGS", "Nikhat", "", [])
    base = {"trip_date": dt.date(2026, 8, 5), "vehicle_number": "", "status": "Verified"}
    store.sync_batch_records(batch_id, "RTGS", [
        {**base, "amount": 1000, "rtgs_data": {"Amount": 1000}},
        {**base, "amount": 2000, "rtgs_data": {"Amount": 2000}},
    ], "Nikhat", "initial_review")
    store.sync_batch_records(batch_id, "RTGS", [
        {**base, "amount": 1500, "rtgs_data": {"Amount": 1500}},
    ], "Nikhat", "manual_edit")
    active = store.get_batch_requests(batch_id, "RTGS")
    all_rows = store.get_batch_requests(batch_id, "RTGS", include_cancelled=True)
    assert len(active) == 1 and float(active[0]["amount"]) == 1500
    assert len(all_rows) == 2 and all_rows[1]["status"] == "Cancelled"


def test_explicit_batch_delete_removes_rows_and_attachments(tmp_path):
    store = RequestStore(f"sqlite:///{tmp_path / 'delete.db'}")
    batch_id = store.create_batch("RTGS", "Nikhat", "", [
        {"filename": "proof.jpg", "mime_type": "image/jpeg", "data": b"proof"},
    ])
    store.sync_batch_records(batch_id, "RTGS", [
        {"trip_date": dt.date(2026, 8, 5), "vehicle_number": "", "status": "Verified"},
    ])
    result = store.delete_batch(batch_id)
    assert result == {"requests": 1, "batches": 1}
    assert store.get_batch(batch_id) is None and store.get_attachments(batch_id) == []


def test_unified_record_can_be_edited_and_deleted_with_revision_history(tmp_path):
    store = WorkflowRequestStore(f"sqlite:///{tmp_path / 'unified.db'}")
    number = store.create({
        "report_scope": "Both", "trip_date": dt.date(2026, 8, 19),
        "vehicle_number": "MH14AB1234", "branch": "Pune", "status": "Submitted",
        "source_filename": "proof.jpg", "source_mime_type": "image/jpeg", "source_image": b"proof",
    })
    store.update(number, {"branch": "Wada"}, "records_tab", "Tester")
    assert store.get(number)["branch"] == "Wada"
    assert store.delete_request(number) == 1
    assert store.get(number) is None


def test_rtgs_done_status_is_persistent(tmp_path):
    store = WorkflowRequestStore(f"sqlite:///{tmp_path / 'rtgs-status.db'}")
    first = store.create({
        "report_scope": "Both", "trip_date": dt.date(2026, 9, 2),
        "vehicle_number": "MH14AB1234", "rtgs_advance": 1200,
    })
    second = store.create({
        "report_scope": "Both", "trip_date": dt.date(2026, 9, 2),
        "vehicle_number": "MH14AB5678", "rtgs_advance": 800,
    })
    assert store.get(first)["rtgs_done"] is False
    assert store.mark_rtgs_done([first]) == 1
    assert store.get(first)["rtgs_done"] is True
    assert store.get(second)["rtgs_done"] is False


def test_activity_log_is_persistent_and_newest_first(tmp_path):
    database = f"sqlite:///{tmp_path / 'activity.db'}"
    store = WorkflowRequestStore(database)
    store.log_action("Nitish", "Created trip record", "REQ-1", "Request - 23/08/26")
    store.log_action("Ashok", "Downloaded DTR report", details="01/08/2026 to 31/08/2026")

    logs = WorkflowRequestStore(database).list_activity_logs()
    assert [row["user_name"] for row in logs] == ["Ashok", "Nitish"]
    assert logs[0]["action"] == "Downloaded DTR report"
    assert logs[1]["request_number"] == "REQ-1"


def test_pnl_uses_trip_margin_and_direct_expense_categories():
    trips = [{"revenue": 100000, "transporter_freight": 70000, "branch": "Pune", "diesel_advance": 2500,
              "dtr_data": '{"Toll Expense": 500}'}]
    expenses = [{"categories": {"Salary": 5000, "Rent": 3000}}]
    rows = pnl_summary(trips, expenses)
    values = {row["Particular"]: row["Amount"] for row in rows}
    assert values["Gross Contribution"] == 30000
    assert values["Branch"] == "Pune"
    assert values["Toll charges"] == -500
    assert values["Diesel"] == -2500
    assert values["Additional expenses"] == -8000
    assert values["Total Direct Expenses"] == -8000
    assert values["Net Profit / (Loss)"] == 19000
    workbook = load_workbook(BytesIO(export_pnl(trips, expenses, dt.date(2026, 8, 1), dt.date(2026, 8, 31))))
    assert workbook["P&L"]["A1"].value.startswith("Profit & Loss")
    assert len(DIRECT_EXPENSE_COLUMNS) == 16
    assert "Unloading charges" in DIRECT_EXPENSE_COLUMNS
    assert "Tyre Purchased" in DIRECT_EXPENSE_COLUMNS
    assert "RTO Challan & Fine" in DIRECT_EXPENSE_COLUMNS


def test_pnl_includes_manish_passing_expense():
    rows = pnl_summary([], [{"categories": {"Passing expense": 1750}}])
    values = {row["Particular"]: row["Amount"] for row in rows}
    assert values["Passing expense"] == -1750
    assert values["Total Direct Expenses"] == -1750
    assert values["Net Profit / (Loss)"] == -1750


def test_pnl_includes_nikhat_debit_as_a_direct_expense():
    rows = pnl_summary([], [{"categories": {"Debit": 2250}}])
    values = {row["Particular"]: row["Amount"] for row in rows}
    assert values["Debit"] == -2250
    assert values["Total Direct Expenses"] == -2250
    assert values["Net Profit / (Loss)"] == -2250

    branch = branch_pnl_summary([], [{"branch": "Andheri", "categories": {"Debit": 2250}}])[0]
    assert branch["Debit"] == 2250
    assert branch["Expense"] == 2250
    assert branch["Profit"] == -2250


def test_own_vehicle_pnl_uses_requested_expenses():
    trips = [{
        "ownership_type": "Own", "revenue": 50000, "upi": 2500, "diesel_advance": 8000,
        "dtr_data": '{"Toll Expense": 1000, "Repairs & Maintenance": 1500}',
    }]
    expenses = [{"categories": {
        "Driver's salary": 5000, "EMI": 3000, "Insurance": 2000, "Vehicle Tax": 500,
        "RTO Challan & Fine": 750,
    }}]
    rows = vehicle_pnl_summary(trips, expenses, "Own")
    values = {row["Particular"]: row["Amount"] for row in rows}
    assert list(values) == [
        "Revenue freight", "Route expenses (UPI)", "Toll charges", "Diesel amount",
        "Driver's salary", "EMI", "Insurance", "Vehicle Tax",
        "Repair and maintenance", "RTO Challan & Fine", "Debit", "Net Profit / (Loss)",
    ]
    assert values["Route expenses (UPI)"] == -2500
    assert values["Repair and maintenance"] == -1500
    assert values["RTO Challan & Fine"] == -750
    assert values["Net Profit / (Loss)"] == 25750


def test_own_vehicle_pnl_recovers_upi_from_embedded_dtr_data():
    trips = [{
        "ownership_type": "Own", "revenue": 10000, "upi": 0,
        "dtr_data": '{"UPI": 2750}',
    }]
    values = {row["Particular"]: row["Amount"] for row in vehicle_pnl_summary(trips, [], "Own")}
    assert values["Route expenses (UPI)"] == -2750
    assert values["Net Profit / (Loss)"] == 7250


def test_outside_vehicle_pnl_uses_transporter_and_additional_expenses():
    trips = [{"ownership_type": "Outside", "revenue": 50000, "transporter_freight": 35000}]
    expenses = [{"amount": 2000, "categories": {"Office & General expenses": 2000}}]
    rows = vehicle_pnl_summary(trips, expenses, "Outside")
    assert rows == [
        {"Particular": "Revenue", "Amount": 50000},
        {"Particular": "Transporter Freight", "Amount": -35000},
        {"Particular": "Additional expenses", "Amount": -2000},
        {"Particular": "Debit", "Amount": 0},
        {"Particular": "Net Profit / (Loss)", "Amount": 13000},
    ]


def test_outside_vehicle_pnl_shows_debit_without_double_counting_it():
    rows = vehicle_pnl_summary([], [{
        "ownership_type": "Outside", "amount": 2500,
        "categories": {"Debit": 1500, "Extra Expense": 1000},
    }], "Outside")
    values = {row["Particular"]: row["Amount"] for row in rows}
    assert values["Additional expenses"] == -1000
    assert values["Debit"] == -1500
    assert values["Net Profit / (Loss)"] == -2500


def test_own_and_outside_pnl_are_horizontal_and_branch_wise():
    trips = [
        {"branch": "Pune", "ownership_type": "Own", "vehicle_number": "OWN-1", "revenue": 10000, "upi": 1000},
        {"branch": "Wada", "ownership_type": "Own", "vehicle_number": "OWN-2", "revenue": 8000, "diesel_advance": 2000},
        {"branch": "Pune", "ownership_type": "Outside", "vehicle_number": "OUT-1", "revenue": 20000, "transporter_freight": 15000},
    ]
    expenses = [
        {"vehicle_number": "OWN-1", "categories": {"Driver's salary": 500}},
        {"vehicle_number": "OUT-1", "amount": 750, "categories": {"Extra Expense": 750}},
    ]
    own = branch_vehicle_pnl_summary(trips, expenses, "Own")
    outside = branch_vehicle_pnl_summary(trips, expenses, "Outside")
    assert [row["Branch"] for row in own] == ["Pune", "Wada", "Total"]
    assert own[0]["Revenue freight"] == 10000 and own[0]["Driver's salary"] == -500
    assert own[-1]["Net Profit / (Loss)"] == 14500
    assert [row["Branch"] for row in outside] == ["Pune", "Total"]
    assert outside[0]["Transporter Freight"] == -15000
    assert outside[0]["Additional expenses"] == -750


def test_both_vehicle_pnl_is_horizontal_and_branch_wise():
    trips = [
        {"branch": "Pune", "ownership_type": "Own", "vehicle_number": "OWN-1", "revenue": 20000,
         "upi": 1000, "diesel_advance": 4000, "dtr_data": '{"Toll Expense": 500}'},
        {"branch": "Wada", "ownership_type": "Outside", "vehicle_number": "OUT-1", "revenue": 30000,
         "transporter_freight": 22000},
    ]
    expenses = [{
        "vehicle_number": "OWN-1", "amount": 2300,
        "categories": {"Driver's salary": 2000, "Extra Expense": 300, "RTO Challan & Fine": 700},
    }]
    rows = branch_pnl_summary(trips, expenses)
    assert list(rows[0]) == BRANCH_PNL_COLUMNS
    assert [row["Branch"] for row in rows] == ["Pune", "Wada", "Total"]
    pune, wada, total = rows
    assert (pune["Revenue-Own"], pune["UPI"], pune["Diesel"], pune["Toll"]) == (20000, 1000, 4000, 500)
    assert pune["Driver's Salary"] == 2000
    assert pune["Extra Exp"] == 1000
    assert (pune["Expense"], pune["Profit"]) == (8500, 11500)
    assert (wada["Revenue OS"], wada["Transporter Freight"], wada["Profit"]) == (30000, 22000, 8000)
    assert (total["Total Revenue"], total["Expense"], total["Profit"]) == (50000, 30500, 19500)


def test_vehicle_wise_pnl_uses_one_dominant_branch_and_ownership():
    trips = [
        {"vehicle_number": "MH04LE8412", "branch": "Andheri", "ownership_type": "Outside", "revenue": 5000, "transporter_freight": 4000},
        {"vehicle_number": "MH04LE8412", "branch": "Andheri", "ownership_type": "Outside", "revenue": 6000, "transporter_freight": 4500},
        {"vehicle_number": "MH04LE8412", "branch": "Wada", "ownership_type": "Own", "revenue": 7000},
    ]
    row = vehicle_number_pnl_summary(trips, [])[0]
    assert row["Branch"] == "Andheri"
    assert row["Ownership"] == "Outside"
    assert row["Revenue-Own"] == 0
    assert row["Revenue OS"] == 18000


def test_vehicle_wise_pnl_omits_incomplete_zero_value_rows_and_infers_ownership():
    rows = vehicle_number_pnl_summary([
        {"vehicle_number": "ZERO-1", "branch": "Pune", "ownership_type": ""},
        {"vehicle_number": "PAID-1", "branch": "Pune", "ownership_type": "", "revenue": 10000, "transporter_freight": 8000},
    ], [])
    assert [row["Vehicle No."] for row in rows] == ["PAID1", "Total"]
    assert rows[0]["Ownership"] == "Outside"


def test_branch_vehicle_pnl_tolerates_transient_empty_filter_value():
    rows = branch_vehicle_pnl_summary([
        {"branch": "Pune", "ownership_type": "Own", "revenue": 1000},
    ], [], None)
    assert rows[0]["Branch"] == "Pune"


def test_both_pnl_splits_insurance_and_vehicle_tax_and_rounds_currency():
    rows = branch_pnl_summary([], [{
        "branch": "Pune",
        "categories": {"Insurance": 1289.7220708446866, "Vehicle Tax": 100.128},
    }])
    pune = rows[0]
    assert "Ins/Tax" not in pune
    assert pune["Insurance"] == 1289.72
    assert pune["Vehicle Tax"] == 100.13
    assert pune["Expense"] == 1389.85
    assert pune["Profit"] == -1389.85

    workbook = load_workbook(BytesIO(export_pnl(
        [], [{"branch": "Pune", "categories": {
            "Insurance": 1289.7220708446866, "Vehicle Tax": 100.128,
        }}], dt.date(2026, 9, 1), dt.date(2026, 9, 30), "Both",
    )))
    headers = [cell.value for cell in workbook["P&L"][3]]
    assert "Insurance" in headers and "Vehicle Tax" in headers and "Ins/Tax" not in headers
    assert workbook["P&L"].cell(row=4, column=2).number_format == "₹#,##,##0.00;[Red]-₹#,##,##0.00"


def test_vehicle_number_wise_pnl_groups_normalized_numbers_and_reconciles_total():
    trips = [
        {"branch": "Pune", "ownership_type": "Own", "vehicle_number": "MH 04 LE 8409", "revenue": 20000,
         "upi": 1000, "diesel_advance": 4000, "dtr_data": '{"Toll Expense": 500}'},
        {"branch": "Pune", "ownership_type": "Own", "vehicle_number": "mh04le8409", "revenue": 10000,
         "upi": 500},
        {"branch": "Wada", "ownership_type": "Outside", "vehicle_number": "MH14AB1234", "revenue": 30000,
         "transporter_freight": 22000},
    ]
    expenses = [{"vehicle_number": "MH-04-LE-8409", "amount": 2000, "categories": {"Driver's salary": 2000}}]
    rows = vehicle_number_pnl_summary(trips, expenses)
    assert list(rows[0]) == VEHICLE_NO_PNL_COLUMNS
    assert [row["Vehicle No."] for row in rows] == ["MH04LE8409", "MH14AB1234", "Total"]
    assert rows[0]["Total Revenue"] == 30000
    assert rows[0]["Driver's Salary"] == 2000
    assert rows[0]["Profit"] == 22000
    assert rows[-1]["Total Revenue"] == 60000
    assert rows[-1]["Profit"] == 30000
    workbook = load_workbook(BytesIO(export_pnl(
        trips, expenses, dt.date(2026, 9, 1), dt.date(2026, 9, 30), "Vehicle No. Wise",
    )))
    assert [cell.value for cell in workbook["P&L"][3]] == VEHICLE_NO_PNL_COLUMNS


def test_business_memory_uses_repeated_verified_records_without_guessing():
    rows = [
        {"status": "Verified", "report_scope": "Both", "vehicle_number": "MH14JL9818",
         "vehicle_type": "10MT", "transporter_name": "XYZ", "company_name": "SG", "branch": "Pune",
         "beneficiary_name": "Demo", "rtgs_data": '{"BENE_ACC_NO":"00123","BENE_IFSC":"ICIC0001"}'},
        {"status": "Verified", "report_scope": "Both", "vehicle_number": "MH 14 JL 9818",
         "vehicle_type": "10MT", "transporter_name": "XYZ", "company_name": "SG", "branch": "Pune",
         "beneficiary_name": "Demo", "rtgs_data": '{"BENE_ACC_NO":"00123","BENE_IFSC":"ICIC0001"}'},
        {"status": "Cancelled", "report_scope": "Both", "vehicle_number": "MH14JL9818",
         "vehicle_type": "99MT", "transporter_name": "Wrong"},
    ]
    memory = build_business_memory(rows)
    vehicle = recall(memory, "vehicles", "mh-14-jl-9818")
    assert vehicle["vehicle_capacity"] == ("10MT", 2)
    assert vehicle["transporter_name"] == ("XYZ", 2)
    assert recall(memory, "companies", "sg")["branch"] == ("Pune", 2)
    assert recall(memory, "beneficiaries", "demo")["account_number"] == ("00123", 2)
    transporter = recall(memory, "transporters", "x-y-z")
    assert transporter["transporter_name"] == ("XYZ", 2)
    assert transporter["beneficiary_name"] == ("Demo", 2)
    assert transporter["account_number"] == ("00123", 2)
    assert transporter["ifsc"] == ("ICIC0001", 2)
    assert recall(memory, "vehicles", "UNKNOWN") == {}


def test_business_memory_never_reuses_ashokbhai_alias():
    memory = build_business_memory([{
        "status": "Verified", "report_scope": "Both", "vehicle_number": "GJ06AB1234",
        "dtr_data": '{"Veh Placed by":"Ashokbhai"}',
    }])
    assert recall(memory, "vehicles", "GJ06AB1234")["vehicle_placed_by"] == ("Ashok", 1)


def test_business_memory_ignores_ashok_transporter_placeholder():
    memory = build_business_memory([{
        "status": "Verified", "report_scope": "Both", "created_by": "Ashok",
        "vehicle_number": "GJ06AB1234", "transporter_name": "A", "beneficiary_name": "Unknown",
    }])
    assert recall(memory, "transporters", "A") == {}
    assert "transporter_name" not in recall(memory, "vehicles", "GJ06AB1234")


def test_new_ashok_profile_records_learn_transporter_beneficiary_details():
    memory = build_business_memory([{
        "status": "Verified", "report_scope": "Both", "created_by": "Ashok",
        "vehicle_number": "GJ06AB1234", "transporter_name": "ABC Transport",
        "beneficiary_name": "Correct Beneficiary",
        "rtgs_data": '{"BENE_ACC_NO":"5678","BENE_IFSC":"NEW0001"}',
        "dtr_data": '{"_beneficiary_profile_version":2}',
    }])
    assert recall(memory, "transporters", "ABC Transport") == {
        "transporter_name": ("ABC Transport", 1),
        "beneficiary_name": ("Correct Beneficiary", 1),
        "account_number": ("5678", 1),
        "ifsc": ("NEW0001", 1),
    }


def test_operational_dtr_export_uses_full_reference_shape():
    frame = pd.DataFrame([{column: "" for column in OPERATIONAL_DTR_COLUMNS}])
    frame.loc[0, "LR No."] = "00127"
    frame.loc[0, "Toll Expense"] = 750
    frame.loc[0, "Repairs & Maintenance"] = 1250
    ws = load_workbook(BytesIO(export_operational_dtr(frame)))["DTR"]
    headers = [cell.value for cell in ws[1]]
    assert len(headers) == 34 and "Company Name" in headers and "Compnay Name" not in headers
    assert "LR No." in headers and "UPI " in headers
    payment_index = headers.index("Payment")
    assert headers[payment_index + 1:payment_index + 3] == [
        "Toll Expense", "Repairs & Maintenance",
    ]
    assert ws.cell(2, payment_index + 2).value == 750
    assert ws.cell(2, payment_index + 3).value == 1250
    lr_cell = ws.cell(2, headers.index('LR No.') + 1)
    assert lr_cell.value == "00127" and lr_cell.number_format == "@"


def test_edited_dtr_preview_values_feed_the_download():
    preview = pd.DataFrame([{column: "" for column in OPERATIONAL_DTR_COLUMNS}]).rename(
        columns={"Compnay Name": "Company Name"}
    )
    preview.loc[0, "Company Name"] = "Edited Company"
    preview.loc[0, "Revenue"] = 9876.5
    edited = edited_dtr_frame(preview)
    assert edited.loc[0, "Compnay Name"] == "Edited Company"
    workbook = load_workbook(BytesIO(export_operational_dtr(edited)))["DTR"]
    headers = [cell.value for cell in workbook[1]]
    assert workbook.cell(2, headers.index("Company Name") + 1).value == "Edited Company"
    assert workbook.cell(2, headers.index("Revenue") + 1).value == 9876.5


def test_hot_deploy_modules_expose_current_workflow_contract():
    assert callable(workflow_convert_rtgs_to_dtr)
    assert hasattr(WorkflowRequestStore, "list_batches")
    assert hasattr(WorkflowRequestStore, "sync_batch_records")
    assert hasattr(WorkflowRequestStore, "delete_batch")
    assert hasattr(ActiveRequestStore, "attach_evidence")
    assert hasattr(ActiveRequestStore, "get_evidence")
    from src.records_store_v37 import RequestStore as CatalogRequestStore
    assert hasattr(CatalogRequestStore, "custom_company_names")
    assert callable(workflow_branch_vehicle_pnl_summary)


def test_pnl_excludes_vijay_repairs_and_keeps_other_expenses():
    trips = [{"branch": "Andheri", "ownership_type": "Own", "created_by": "Vijay",
              "revenue": 10000, "dtr_data": {"Repairs & Maintenance": 600}}]
    expenses = [
        {"branch": "Andheri", "created_by": "Vijay", "amount": 1300,
         "categories": {"Repair and maintenance": 1000, "EMI": 300}},
        {"branch": "Andheri", "created_by": "Nikhat", "amount": 400,
         "categories": {"Repair and maintenance": 400}},
    ]
    branch = branch_pnl_summary(trips, expenses)[0]
    assert (branch["R & M"], branch["Expense"], branch["Profit"]) == (400, 700, 9300)
    own = {row["Particular"]: row["Amount"] for row in vehicle_pnl_summary(trips, expenses, "Own")}
    assert own["Repair and maintenance"] == -400
    assert own["Net Profit / (Loss)"] == 9300
    outside = {row["Particular"]: row["Amount"] for row in vehicle_pnl_summary([], expenses, "Outside")}
    assert outside["Additional expenses"] == -700
