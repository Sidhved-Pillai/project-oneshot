import datetime as dt
import json

import pytest
from streamlit.testing.v1 import AppTest

from src.request_store import RequestStore
from src.vijay_lr_matching import active_vijay_trips, attachment_key, match_trip, save_match


def make_trip(store, invoice, vehicle="MH04AB1234", **fields):
    return store.create({
        "created_by": "Vijay", "report_scope": "DTR", "status": "Verified",
        "trip_date": dt.date(2026, 12, 24), "vehicle_number": vehicle,
        "invoice_number": invoice, "dtr_data": {"LR Status": "Pending"},
        **fields,
    })


def test_matches_exact_identifiers_and_rejects_ambiguous_files(tmp_path):
    store = RequestStore(f'sqlite:///{tmp_path / "lr.db"}')
    first = make_trip(store, "TON270000100 / TON270000101")
    second = make_trip(store, "TON270000100", vehicle="MH04AB4321")
    make_trip(store, "TON270000099", created_by="Shyam")
    candidates = active_vijay_trips(store)
    assert {row["request_number"] for row in candidates} == {first, second}
    assert match_trip([{"invoice_number": "TON270000101"}], candidates)[0]["request_number"] == first
    assert match_trip([{"invoice_number": "TON270000100"}], candidates)[0] is None
    assert match_trip([{"invoice_number": "TON270000100", "vehicle_number": "MH04AB4321"}],
                      candidates)[0]["request_number"] == second
    assert match_trip([{"vehicle_number": "MH04AB4321"}], candidates)[0] is None
    assert match_trip([{"invoice_number": "TON270000101"},
                       {"invoice_number": "TON270000100", "vehicle_number": "MH04AB4321"}], candidates)[0] is None


def test_saves_evidence_and_lr_status_atomically_and_preserves_extra_photos(tmp_path, monkeypatch):
    store = RequestStore(f'sqlite:///{tmp_path / "lr.db"}')
    number = make_trip(store, "TON270000100")
    match = store.get(number)
    first = {"filename": "first.jpg", "mime_type": "image/jpeg", "data": b"first"}
    extra = {"filename": "second.jpg", "mime_type": "image/jpeg", "data": b"second"}

    def fail(*args, **kwargs):
        raise RuntimeError("Receipt failed")

    with monkeypatch.context() as patch:
        patch.setattr(store, "mark_invoice_received", fail)
        with pytest.raises(RuntimeError):
            save_match(store, "Vijay", match, first)
    assert not store.get_evidence(number)["source_image"]
    assert json.loads(store.get(number)["dtr_data"])["LR Status"] == "Pending"

    with pytest.raises(ValueError, match="only to Vijay"):
        save_match(store, "Shyam", match, first)
    save_match(store, "Vijay", match, first)
    data = json.loads(store.get(number)["dtr_data"])
    assert data["LR Status"] == "Received" and data["_hard_copy_received_by"] == "Vijay"
    assert store.get_evidence(number)["source_image"] == b"first"
    save_match(store, "Vijay", match, extra)
    save_match(store, "Vijay", match, extra)
    assert [item["payload"] for item in store.get_attachments(attachment_key(number))] == [b"second"]
    assert store.get_evidence(number)["source_image"] == b"first"


def test_match_lr_upload_screen_renders(tmp_path):
    app = AppTest.from_string(f"""
from src.request_store import RequestStore
from src.vijay_lr_ui import render_match_lr
store = RequestStore({f'sqlite:///{tmp_path / "ui.db"}'!r})
render_match_lr(store, None, "key", None)
""").run()
    assert not app.exception
    assert any("Upload Invoices" in item.value for item in app.markdown)
    assert any("Recent Uploads" in item.value for item in app.markdown)


def test_batch_progress_saves_result_and_persisted_history(tmp_path):
    url = f'sqlite:///{tmp_path / "batch.db"}'
    store = RequestStore(url)
    number = make_trip(store, "TON270000100")
    app = AppTest.from_string(f"""
import streamlit as st
from types import SimpleNamespace
from src.request_store import RequestStore
from src.vijay_lr_matching import active_vijay_trips
from src.vijay_lr_ui import JOB, render_match_lr
store = RequestStore({url!r})
def extract(*args, **kwargs):
    row = SimpleNamespace(model_dump=lambda: {{"invoice_number": "TON270000100"}})
    return SimpleNamespace(rows=[row]), "test"
if "seeded" not in st.session_state:
    st.session_state.seeded = True
    st.session_state[JOB] = {{
        "id": "test-batch", "started": "29 Dec 2026, 05:37 PM",
        "files": [{{"filename": "invoice.jpg", "mime_type": "image/jpeg", "data": b"invoice"}}],
        "candidates": active_vijay_trips(store), "results": [],
    }}
render_match_lr(store, extract, "key", None)
""").run()
    assert not app.exception
    assert any("Matching Invoices with Trip Records" in item.value for item in app.markdown)
    app.run()
    assert not app.exception
    assert any("Matching Completed" in item.value for item in app.markdown)
    assert any("Matched Trips (1)" in item.value for item in app.markdown)
    assert store.get_evidence(number)["source_image"] == b"invoice"
    assert json.loads(store.get(number)["dtr_data"])["LR Status"] == "Received"
    from src.vijay_lr_matching import recent_uploads
    assert recent_uploads(store)[0]["results"][0]["record"] == number


def test_index_matches_existing_ambiguity_and_exact_identity(tmp_path):
    from src.vijay_lr_matching import CandidateIndex
    store = RequestStore(f'sqlite:///{tmp_path / "index.db"}')
    first = make_trip(store, "TON270000100 / TON270000101")
    second = make_trip(store, "TON270000100", vehicle="MH04AB4321")
    candidates = active_vijay_trips(store)
    assert all('beneficiary_name' not in row and 'rtgs_data' not in row for row in candidates)
    index = CandidateIndex(candidates)
    assert match_trip([{"invoice_number": "TON270000101"}], index)[0]["request_number"] == first
    assert match_trip([{"invoice_number": "TON270000100"}], index)[0] is None
    assert match_trip([{"invoice_number": "TON270000100", "vehicle_number": "MH04AB4321"}], index)[0]["request_number"] == second


def test_two_scans_are_concurrent_but_saves_ordered_and_failure_isolated(tmp_path):
    from types import SimpleNamespace
    from threading import Barrier
    from src.vijay_lr_ui import _process
    store = RequestStore(f'sqlite:///{tmp_path / "parallel.db"}')
    first = make_trip(store, "TON270000100")
    second = make_trip(store, "TON270000101")
    barrier = Barrier(2, timeout=5)
    def extract(*args, **kwargs):
        file = args[3][0]
        barrier.wait()
        if file["filename"] == "bad.jpg":
            raise ValueError("Unreadable")
        row = SimpleNamespace(model_dump=lambda: {"invoice_number": "TON270000100"})
        return SimpleNamespace(rows=[row]), "test"
    job = {"files": [{"filename": "good.jpg", "mime_type": "image/jpeg", "data": b"good"},
                     {"filename": "bad.jpg", "mime_type": "image/jpeg", "data": b"bad"},
                     {"filename": "later.jpg", "mime_type": "image/jpeg", "data": b"later"}],
           "candidates": active_vijay_trips(store), "results": []}
    _process(store, job, extract, "key", None)
    assert [result["filename"] for result in job["results"]] == ["good.jpg", "bad.jpg"]
    assert job["results"][0]["record"] == first
    assert job["results"][1]["reason"]
    assert store.get_evidence(first)["source_image"] == b"good"
    assert not store.get_evidence(second)["source_image"]
    assert job["files"][0] == {"filename": "good.jpg"}
    assert job["files"][2]["data"] == b"later"


def test_parallel_same_trip_keeps_extra_evidence_sequentially(tmp_path):
    from types import SimpleNamespace
    from src.vijay_lr_ui import _process
    store = RequestStore(f'sqlite:///{tmp_path / "same-trip.db"}')
    number = make_trip(store, "TON270000100")
    def extract(*args, **kwargs):
        return SimpleNamespace(rows=[SimpleNamespace(model_dump=lambda: {"invoice_number": "TON270000100"})]), "model"
    job = {"files": [{"filename": "a.jpg", "mime_type": "image/jpeg", "data": b"a"},
                     {"filename": "b.jpg", "mime_type": "image/jpeg", "data": b"b"}],
           "candidates": active_vijay_trips(store), "results": []}
    _process(store, job, extract, "key", None)
    assert [result.get("record") for result in job["results"]] == [number,number]
    assert store.get_evidence(number)["source_image"] == b"a"
    assert [item["payload"] for item in store.get_attachments(attachment_key(number))] == [b"b"]
