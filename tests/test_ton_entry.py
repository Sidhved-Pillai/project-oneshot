from datetime import date

from src.ton_invoice import BISLERI_COMPANY
from tests.test_batched_interactions import trip_app


def test_vijay_company_is_fixed_and_ton_uses_the_same_customer():
    app = trip_app("Vijay", initial_state={
        "test_company_name": "Saint Gobain - Weber", "test_customer_name": "Original customer",
        "test_date": date(2026, 10, 1),
    })
    company = app.selectbox(key="test_company_name")
    assert company.disabled and company.value == BISLERI_COMPANY

    app.text_input(key="test_invoice_number").set_value("ton-12345").run()
    assert not app.exception
    customer = app.text_input(key="test_ton_customer")
    assert customer.disabled and customer.value == BISLERI_COMPANY
    payload = app.session_state["test_payload"]
    assert payload["company_name"] == payload["dtr_data"]["Customer Name"] == BISLERI_COMPANY
    assert payload["revenue"] == 5127

    app.text_input(key="test_invoice_number").set_value("MUMCIN270123456").run()
    assert not app.exception
    assert app.selectbox(key="test_customer_name").value == "Original customer"
    assert app.selectbox(key="test_company_name").value == BISLERI_COMPANY


def test_ton_overrides_both_names_for_other_members():
    app = trip_app("Ajit", initial_state={
        "test_company_name": "Saint Gobain - Gyproc", "test_customer_name": "Original customer",
        "test_invoice_number": "9102085603", "test_invoice_number_2": "TON/12345",
    })
    assert not app.exception
    assert app.text_input(key="test_ton_company").value == BISLERI_COMPANY
    assert app.text_input(key="test_ton_customer").value == BISLERI_COMPANY
    payload = app.session_state["test_payload"]
    assert payload["company_name"] == payload["dtr_data"]["Customer Name"] == BISLERI_COMPANY

    app.text_input(key="test_invoice_number_2").set_value("9102085604").run()
    assert not app.exception
    assert app.selectbox(key="test_company_name").value == "Saint Gobain - Gyproc"
    assert app.text_input(key="test_customer_name").value == "Original customer"
