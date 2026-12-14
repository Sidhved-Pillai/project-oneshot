from datetime import date
from types import SimpleNamespace

from src.ai_intake import UnifiedIntakeRow
from src.case_jar import case_jar_totals
from src.invoice_recovery import recover_entry_fields, scan_context
from src.vijay_freight import revenue_freight, saved_customers
from tests.test_batched_interactions import trip_app


def test_workbook_rate_respects_customer_destination_depot_and_revision():
    def rate(origin, destination, day):
        return revenue_freight("A to Z", origin, destination, day, "MUMCIN270123456", [])

    assert rate("Thane Depot", "Kalyan West", date(2026, 8, 31)) == 4509
    assert rate("Thane Depot", "Kalyan West", date(2026, 9, 1)) == 5309
    assert rate("Andheri", "Kalyan West", date(2026, 9, 1)) == 5873
    assert rate("Bhiwandi", "Kalyan West", date(2026, 9, 1)) == 0
    assert rate("Andheri", "Kalyan East", date(2026, 9, 1)) is None
    assert rate("Andheri", "Kalyan West", None) is None
    assert revenue_freight("", "", "", date(2026, 9, 1), "TON123", []) == 5127


def test_unknown_customer_only_reuses_their_saved_rate_on_the_same_route():
    row = {"created_by": "Vijay", "trip_date": "2026-10-02", "from_location": "Vasai",
           "to_location": "Pen", "dtr_data": '{"Customer Name":"New Customer"}', "revenue": 4242}
    customers = saved_customers([row, {**row, "created_by": "Manish", "revenue": 9000}])
    day = date(2026, 11, 1)
    assert revenue_freight("New Customer", "Vasai", "Pen", day, "", customers) == 4242
    assert revenue_freight("New Customer", "Thane", "Pen", day, "", customers) is None


def test_vijay_form_updates_revenue_when_depot_changes_and_keeps_manual_edit():
    rows = [{"from_location": "Vasai", "to_location": "Kalyan West"}]
    app = trip_app("Vijay", rows, {"test_customer_name": "A TO Z", "test_from_location": "Thane",
                                  "test_to_location": "Kalyan West", "test_date": date(2026, 10, 1)})
    get_rate = lambda: app.number_input(key="test_revenue")
    assert get_rate().value == 5309
    app.selectbox(key="test_from_location").select("Vasai").run()
    assert get_rate().value == 7309
    get_rate().set_value(8000).run()
    app.selectbox(key="test_from_location").select("Thane").run()
    assert not app.exception
    assert get_rate().value == 8000


def test_vijay_rereads_unverified_id_and_unusable_product_rows():
    first = UnifiedIntakeRow(date="2026-10-04", invoice_number="123456",
                             items=[{"description": "20 LTR", "qty": None}])
    result = SimpleNamespace(rows=[first])
    second = UnifiedIntakeRow(invoice_number="MUMCIN270123456", items=[
        {"description": "20.0 LITRES", "qty": "1,000.00"},
        {"description": "1.20 LTR", "qty": "12.00"},
        {"description": "Total Qty", "qty": "1012.00"},
    ])
    def extract(_key, _mode, prompt, _files, _model, *, high_detail):
        assert high_detail and "invoice_number" in prompt and "items" in prompt
        return SimpleNamespace(rows=[second]), None

    recover_entry_fields(result, extract, "", scan_context("", "Vijay", ["Andheri"]),
                         [{"mime_type": "application/pdf"}], None, ["Andheri"], [])
    assert first.invoice_number == "MUMCIN270123456"
    assert case_jar_totals(first.items) == (12, 1000)


def test_uploaded_invoice_supplies_visible_number_quantities_and_revenue():
    from src.invoice_numbers import combined_invoice_number, normalized_invoice_numbers
    from tests.test_photo_autofill import functions

    row = UnifiedIntakeRow(
        date="2026-10-01", company_name="Bisleri International Private Limited",
        invoice_number="Invoice No: MUMCIN 270123456", from_location="Andheri Depot",
        delivery_customer_code="MUMC002959", items=[
            {"description": "BISLERI 500ML", "qty": 25},
            {"description": "BISLERI 20 LTR", "qty": 6},
        ],
    )
    scope, state = functions(lambda *args: (SimpleNamespace(rows=[row]), None))
    scope.update(current_user="Vijay", case_jar_totals=case_jar_totals,
                 combined_invoice_number=combined_invoice_number,
                 normalized_invoice_numbers=normalized_invoice_numbers,
                 as_date=date.fromisoformat, OPERATIONS_START=date(2026, 1, 1))
    scope["autofill"]([{"filename": "invoice.pdf", "mime_type": "application/pdf", "data": b"test"}], "", "test")
    app = trip_app("Vijay", initial_state=state)
    assert not app.exception
    values = app.session_state["test_returned_values"]
    assert values["invoice_number"] == values["lr_number"] == "MUMCIN270123456"
    assert (values["cases"], values["jars"], values["revenue"]) == (25, 6, 5873)
    assert (values["customer_name"], values["from_location"], values["to_location"]) == (
        "A TO Z", "Andheri", "Kalyan West",
    )


def test_vijay_restored_legacy_revenue_draft_uses_a_numeric_value():
    from src.entry_drafts import restore_fields

    state = {}
    restore_fields(state, {"values": {"trip_0_revenue": "₹3,844"}})
    app = trip_app("Vijay", initial_state={"test_revenue": state["trip_0_revenue"]})
    assert not app.exception
    assert app.number_input(key="test_revenue").value == 3844.0


def test_streamlit_accepts_revenue_restored_in_the_widget_rerun():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string("""
import streamlit as st
from src.entry_drafts import restore_fields
from src.vijay_freight import apply_revenue_suggestion

for index, (old, suggestion) in enumerate([
    ('₹3,844', 5309), ('5873', None), ('Select revenue freight', 7309),
    ('', None), ('nan', None), (float('inf'), None), (-10, None),
    (True, None), ([3844], None), (0, 5309),
]):
    prefix = f'trip_{index}'
    key = f'{prefix}_revenue'
    restore_fields(st.session_state, {
        'generations': {'trip': index}, 'values': {key: old},
    }, prefer_current=False)
    apply_revenue_suggestion(st.session_state, prefix, suggestion)
    st.number_input('Revenue freight', min_value=0.0, value=None, key=key)
""").run()
    assert not app.exception
    assert [field.value for field in app.number_input] == [
        3844.0, 5873.0, 7309.0, None, None, None, None, None, None, 0.0,
    ]


def test_remembered_freight_reuses_the_base_without_unloading():
    row = {"created_by": "Vijay", "trip_date": "2026-11-01", "from_location": "Vasai",
           "to_location": "Pen", "dtr_data": {"Customer Name": "New Customer",
           "Unloading Charges": 1000, "_unloading_in_revenue": True}, "revenue": 9000}
    assert revenue_freight("New Customer", "Vasai", "Pen", date(2026, 12, 1), "",
                           saved_customers([row])) == 8000
    legacy = {**row, "dtr_data": {"Customer Name": "New Customer", "Unloading Charges": 1000}}
    assert revenue_freight("New Customer", "Vasai", "Pen", date(2026, 12, 1), "",
                           saved_customers([legacy])) == 9000
