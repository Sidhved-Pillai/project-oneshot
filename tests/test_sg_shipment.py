import datetime as dt
import json
from types import SimpleNamespace

import pytest
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from src.ai_intake import UnifiedIntakeRow
from src.request_store import RequestStore


@pytest.mark.parametrize(
    "brand,document,shipment",
    [
        ("Gyproc", "invoice", "00078125"),
        ("Weber", "invoice", ""),
        ("Gyproc", "lorry receipt", "00078125"),
        ("Bisleri", "invoice", "00078125"),
    ],
)
def test_shipment_field_follows_invoice_upload_and_saves_separately(
    tmp_path, monkeypatch, brand, document, shipment,
):
    database = f'sqlite:///{tmp_path / "shipments.db"}'
    monkeypatch.setenv("DATABASE_URL", database)
    monkeypatch.setattr("src.entry_drafts.entry_draft_bridge", lambda *args: None)
    monkeypatch.setattr("src.invoice_recovery_v4.recover_entry_fields", lambda result, *args: result)
    company = f"Saint Gobain - {brand}" if brand != "Bisleri" else "Bisleri International Private Limited"
    row = UnifiedIntakeRow(
        company_name=company, date=dt.date.today().isoformat(), branch="Pune",
        vehicle_number="MH12AB1234", from_location="Pune", to_location="Wada",
        invoice_number="9102085603", lr_number="LR123",
        is_saint_gobain_invoice=document == "invoice", shipment_number=shipment,
    )
    monkeypatch.setattr("src.ai_intake_v7.extract_intake",
                        lambda *args: (SimpleNamespace(rows=[row]), None))
    uploads = []
    uploader = DeltaGenerator.file_uploader

    def file_uploader(self, label, *args, **kwargs):
        if kwargs.get("key") == "trip_0_upload":
            return list(uploads)
        return uploader(self, label, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "file_uploader", file_uploader)
    app = AppTest.from_file("app.py", default_timeout=20)
    app.session_state["authenticated"] = True
    app.session_state["authenticated_user"] = "Nitish"
    app.run()
    app.selectbox(key="trip_0_company_name").select(company).run()
    field = "trip_0_shipment_number"
    assert not any(widget.key == field for widget in app.text_input)

    uploads.append(SimpleNamespace(file_id="invoice", name="invoice.pdf",
                                   type="application/pdf", getvalue=lambda: b"invoice"))
    app.run()
    assert not app.exception
    visible = brand != "Bisleri" and document == "invoice"
    assert any(widget.key == field for widget in app.text_input) == visible
    if visible:
        assert app.text_input(key=field).label == "Shipment No. (Only for SG)"
        assert app.text_input(key=field).value == shipment
        app.text_input(key=field).set_value("00098765").run()
        if brand == "Gyproc":
            app.button(key="trip_0_save").click().run()
            assert not app.exception
            record, = RequestStore(database).list()
            data = record["dtr_data"]
            if isinstance(data, str):
                data = json.loads(data)
            assert data["Shipment No."] == "00098765"
            assert data["Invoice No."] == "9102085603"
            assert data["LR No."] == "LR123"
        else:
            uploads.clear()
            app.run()
            assert not app.exception
            assert not any(widget.key == field for widget in app.text_input)
