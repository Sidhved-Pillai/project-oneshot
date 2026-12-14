import datetime as dt
import json
from types import SimpleNamespace

import pytest
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from src.ai_intake import UnifiedIntakeRow
from src.request_store import RequestStore


@pytest.mark.parametrize("company,is_invoice,charge,visible,ownership", [
    ("Bisleri International Private Limited", True, 250.50, True, "Own"),
    ("Bisleri International Private Limited", True, 250.50, True, "Outside"),
    ("Bisleri International Private Limited", True, None, True, "Own"),
    ("Bisleri International Private Limited", False, 250.50, False, "Own"),
    ("Saint Gobain - Gyproc", False, 250.50, False, "Own"),
])
def test_bisleri_unloading_charges_follow_the_uploaded_invoice(
    tmp_path, monkeypatch, company, is_invoice, charge, visible, ownership,
):
    database = f'sqlite:///{tmp_path / "unloading.db"}'
    monkeypatch.setenv("DATABASE_URL", database)
    monkeypatch.setattr("src.entry_drafts.entry_draft_bridge", lambda *args: None)
    monkeypatch.setattr("src.invoice_recovery_v4.recover_entry_fields", lambda result, *args: result)
    row = UnifiedIntakeRow(
        company_name=company, date=dt.date.today().isoformat(), branch="Pune",
        vehicle_number="MH12AB1234", from_location="Pune", to_location="Wada",
        invoice_number="MUMCIN270123456" if "Bisleri" in company else "9102085603",
        lr_number="LR123", is_bisleri_tax_invoice=is_invoice, unloading_charges=charge,
    )
    monkeypatch.setattr("src.ai_intake_v8.extract_intake",
                        lambda *args: (SimpleNamespace(rows=[row]), None))
    uploads = []
    original = DeltaGenerator.file_uploader

    def file_uploader(self, label, *args, **kwargs):
        if kwargs.get("key") == "trip_0_upload":
            return list(uploads)
        return original(self, label, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "file_uploader", file_uploader)
    app = AppTest.from_file("app.py", default_timeout=20)
    app.session_state["authenticated"] = True
    app.session_state["authenticated_user"] = "Nitish"
    app.run()
    app.selectbox(key="trip_0_company_name").select(company).run()
    key = "trip_0_unloading_charges"
    assert not any(widget.key == key for widget in app.number_input)

    uploads.append(SimpleNamespace(file_id="invoice", name="invoice.pdf",
                                   type="application/pdf", getvalue=lambda: b"invoice"))
    app.run()
    assert not app.exception
    assert any(widget.key == key for widget in app.number_input) == visible
    if not visible:
        return
    assert app.number_input(key=key).label == "Unloading Charges"
    assert app.number_input(key=key).value == charge
    app.number_input(key=key).set_value(300.25).run()
    if charge is None:
        uploads.clear()
        app.run()
        assert not app.exception
        assert not any(widget.key == key for widget in app.number_input)
    else:
        app.selectbox(key="trip_0_ownership_type").select(ownership).run()
        app.number_input(key="trip_0_revenue").set_value(8000).run()
        app.number_input(key="trip_0_rtgs_advance").set_value(2000).run()
        if ownership == "Outside":
            app.number_input(key="trip_0_transporter_freight").set_value(8000).run()
            metrics = {metric.label: metric.value for metric in app.metric}
            assert metrics["Transporter freight"] == "₹8,300.25"
            assert metrics["Total advance"] == "₹2,000.00"
            assert metrics["Balance payable"] == "₹6,300.25"
        else:
            assert any("₹8,300.25" in caption.value for caption in app.caption)
        app.button(key="trip_0_save").click().run()
        assert not app.exception
        record, = RequestStore(database).list()
        data = record["dtr_data"]
        if isinstance(data, str):
            data = json.loads(data)
        assert data["Unloading Charges"] == 300.25
        assert data["Invoice No."] == "MUMCIN270123456"
        assert record["total_advance"] == 2000
        assert record["balance_amount"] == 6300.25
        if ownership == "Own":
            assert record["revenue"] == data["Revenue"] == 8300.25
            assert record["transporter_freight"] == 0
        else:
            assert record["transporter_freight"] == data["Transporter Freight"] == 8300.25
            assert record["revenue"] == 8000
