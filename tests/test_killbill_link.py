import datetime as dt
import io
import json
from openpyxl import Workbook
from src.killbill_link import (resolve_links, lazy_evidence, needs_attention, reference,
    mark_link_received, reject_previously_used, DOCUMENT, LINK_STATUS)
from src.invoice_archive import ArchiveError, sha
from src.vijay_workbook import read_workbook, prepare_upload_records
from src.request_store import RequestStore
import pytest

REF = 'KB-' + 'a'*32
OTHER = 'KB-' + 'b'*32
DATA = b'test-only-evidence'
DOC = {"document_id":REF, "object_key":sha(DATA)+".png", "stored_sha256":sha(DATA),
       "filename":"synthetic.png","mime_type":"image/png","size_bytes":len(DATA),
       "vehicle_number":"MH04AB1234","invoice_date":"30-Dec-26","ocr_invoice_number":"12345"}

class FakeArchive:
    def __init__(self):
        self.resolved = []
        self.downloads = []
    def resolve(self, refs):
        self.resolved.append(list(refs))
        return {REF:DOC} if REF in refs else {}
    def download(self, doc):
        self.downloads.append(doc["document_id"])
        return DATA

def row(ref=REF, invoice="12348", vehicle="MH04AB1234", day=dt.date(2026,12,30)):
    return {"created_by":"Vijay","report_scope":"DTR","trip_date":day,"vehicle_number":vehicle,
            "invoice_number":invoice, "ownership_type":"Own","company_name":"Bisleri International Private Limited",
            "from_location":"Andheri","to_location":"Pune","branch":"Andheri","status":"Submitted",
            "dtr_data":{"_vijay_workbook":True,"_vijay_trip_upload":True,DOCUMENT:ref,"LR No.":invoice}}

def test_corrected_invoice_matches_metadata_without_downloading():
    record = row()
    client = FakeArchive()
    resolve_links([record],client)
    assert record["dtr_data"][LINK_STATUS] == "linked"
    assert record["invoice_number"] == "12348" and reference(record)==REF
    assert record["source_filename"]=="synthetic.png" and not record.get("source_image")
    assert client.resolved == [[REF]] and not client.downloads
    assert lazy_evidence(record, None, client)["source_image"]==DATA
    assert client.downloads == [REF]
    assert lazy_evidence(record, {"source_image":b"new"}, client)["source_image"]==b"new"

@pytest.mark.parametrize("records", [[row("")],[row(OTHER)],[row(vehicle="MH04ZZ1234")],[row(day=dt.date(2026,12,29))],[row(),row(invoice="77777")]])
def test_missing_invalid_duplicate_or_conflicting_id_requires_attention(records):
    resolve_links(records,FakeArchive())
    assert all(needs_attention(record) for record in records)
    assert not any(record.get("source_filename") for record in records)

def test_expense_not_linked_and_reused_document_rejected():
    record=row()
    expense={**row(), "report_scope":"Expense"}
    resolve_links([record,expense],FakeArchive())
    assert LINK_STATUS not in expense["dtr_data"]
    reject_previously_used([record],{REF})
    assert needs_attention(record) and not mark_link_received(record)

def test_excel_import_preserves_reference_and_killbill_columns():
    book=Workbook(); sheet=book.active
    sheet.append(["Date","Invoice No","Vehicle No","From","Customer Code","Customer Name","To","Vehicle Type","Case","Jar","Freight Charge","Lookup Status","Document ID","RTGS"])
    sheet.append(["30-Dec-26","12348","MH04AB1234","Andheri","C01","Synthetic","Pune","9MT",5,1,1000,"Matched",REF,100])
    data=io.BytesIO(); book.save(data)
    values=prepare_upload_records(read_workbook("from_killbill.xlsx",data.getvalue())[0])[0]
    assert values["invoice_number"]=="12348" and values["document_id"]==REF
    assert values["revenue"]==1000 and values["vehicle_capacity"]=="9MT" and values["rtgs_advance"]==100

def test_transaction_persists_link_no_binary_and_receipt_can_be_reversed(tmp_path):
    store=RequestStore(f"sqlite:///{tmp_path / 'local-test.db'}")
    record=row()
    resolve_links([record],FakeArchive())
    version=store.save_workbook_draft("Vijay",None,{"published":False})
    store.save_workbook_draft("Vijay",version,None,[record])
    saved, *_=store.dashboard_snapshot(include_payments=False,include_logs=False)
    trip,=saved
    raw=json.loads(trip["dtr_data"])
    assert raw["LR Status"]=="Received" and raw["_hard_copy_received_by"]=="Vijay"
    assert store.get_evidence(trip["request_number"])["source_image"] is None
    assert LINK_STATUS in raw and reference(trip)==REF
    assert store.mark_invoice_received(trip["request_number"],"Vijay",received=False)
    raw=json.loads(store.get(trip["request_number"])["dtr_data"])
    assert raw[LINK_STATUS]=="linked" and "_hard_copy_received_by" not in raw
    # New trip referencing a document already linked to another active record.
    other=row(invoice="99999")
    resolve_links([other],FakeArchive())
    v=store.save_workbook_draft("Vijay",None,{"published":False})
    store.save_workbook_draft("Vijay",v,None,[other])
    saved,*_=store.dashboard_snapshot(include_payments=False,include_logs=False)
    second=next(x for x in saved if x["invoice_number"]=="99999")
    assert needs_attention(second)
    assert not json.loads(second["dtr_data"]).get("_hard_copy_received_by")

def test_metadata_change_is_not_downloaded():
    record=row()
    client=FakeArchive()
    resolve_links([record],client)
    record["dtr_data"]["_killbill_stored_sha256"]="bad"
    with pytest.raises(ArchiveError):
        lazy_evidence(record,None,client)
    assert not client.downloads

def test_full_workbook_ui_links_and_flags_without_download(tmp_path,monkeypatch):
    from streamlit.testing.v1 import AppTest
    db=f"sqlite:///{tmp_path / 'ui-test.db'}"
    monkeypatch.setenv("DATABASE_URL",db)
    monkeypatch.setattr('src.entry_drafts.entry_draft_bridge', lambda user: None)
    archive=FakeArchive()
    monkeypatch.setattr("src.killbill_link.configured_client",lambda:archive)
    book=Workbook(); sheet=book.active
    sheet.append(["Date","Invoice No","Vehicle No","From","Customer Name","To","Vehicle Type","Freight Charge","Document ID","RTGS"])
    sheet.append(["30-Dec-26","12348","MH04AB1234","Andheri","Synthetic A","Pune","9MT",1000,REF,100])
    sheet.append(["30-Dec-26","98765","MH04AB9999","Andheri","Synthetic B","Pune","9MT",2000,OTHER,100])
    data=io.BytesIO(); book.save(data)
    rows=read_workbook("from_killbill.xlsx",data.getvalue())
    store=RequestStore(db)
    store.save_workbook_draft("Vijay",None,{"name":"from_killbill.xlsx","size":len(data.getvalue()),"rows":rows,"published":False,"id":"synthetic-test"})
    app=AppTest.from_file("app.py",default_timeout=30)
    app.session_state["authenticated"]=True
    app.session_state["authenticated_user"]="Vijay"
    app.session_state["is_special_member"]=False
    app.run()
    assert not app.exception
    assert any("need attention" in x.value for x in app.caption)
    assert not archive.downloads
    next(button for button in app.button if button.label=="Send to Records").click().run()
    assert not app.exception
    saved,*_=store.dashboard_snapshot(include_payments=False,include_logs=False)
    assert len(saved)==2
    a=next(x for x in saved if x["invoice_number"]=="12348")
    b=next(x for x in saved if x["invoice_number"]=="98765")
    assert json.loads(a["dtr_data"])["LR Status"]=="Received" and needs_attention(b)
    assert not archive.downloads
