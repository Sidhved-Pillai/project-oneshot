"""Vijay-only, one-request extraction for Bisleri invoice photos and PDFs."""
import math

import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from .ai_intake import ALLOWED_GEMINI_MODELS, DEFAULT_GEMINI_MODEL, _log_usage
from .vijay_invoice_batch import product_quantities


class Product(BaseModel):
    description: str
    qty: float | None


class Invoice(BaseModel):
    invoice_number: str = ''
    date: str = ''
    vehicle_number: str = ''
    vehicle_capacity: str = ''
    company_name: str = ''
    customer_name: str = ''
    delivery_customer_code: str = ''
    from_location: str = ''
    to_location: str = ''
    delivery_address: str = ''
    branch: str = ''
    ownership_type: str = ''
    items: list[Product] = Field(default_factory=list)
    printed_qty_total: float | None = None

    @property
    def invoice_numbers(self):
        return []

    @property
    def lr_invoice_number(self):
        return ''


class InvoiceRead(BaseModel):
    rows: list[Invoice] = Field(default_factory=list)


PROMPT = """Read this Bisleri document even if tilted or partly stamped. Return one row per
distinct invoice, or no rows if it is not a Bisleri invoice or challan.
MUM tax invoice: read Invoice No, Invoice Date, Shipped From and Shipped To.
TON challan: read Document No, Document Date, From Warehouse and To Warehouse.
Preserve the printed number exactly; TON has 12 characters, MUM 15. Do not use customer codes,
purchase references, receiving dates, e-way bill numbers or the acknowledgement as the invoice number.
Read the labelled Vehicle No, including handwritten characters. Use short localities for both
endpoints, put only the delivery address in delivery_address, and take the delivery customer code
from Shipped To. Use the receiving warehouse name for a TON transfer.
Read every distinct product line's description and Qty, including lines with Free Supply marked Yes.
Do not count the total as a product or substitute pack size, UOM, rates, stamp figures or amounts.
Read printed_qty_total from the Qty total only. Leave this null if unreadable. Return null for
unreadable line quantities. Fill branch, vehicle capacity and ownership only if explicit.
Leave unknown text fields empty. Do not calculate quantities or freight."""


@st.cache_data(ttl=3600, max_entries=256, show_spinner=False)
def _read_once(data, mime, model, _api_key):
    # API keys and source text never appear in logs. A failed read is not cached.
    options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1), timeout=45000)
    with genai.Client(api_key=_api_key, http_options=options) as client:
        response = client.models.generate_content(
            model=model,
            contents=[types.Part.from_text(text=PROMPT), types.Part.from_bytes(data=data, mime_type=mime)],
            config=types.GenerateContentConfig(
                response_mime_type='application/json', response_schema=InvoiceRead,
                media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                max_output_tokens=3072,
            ),
        )
        _log_usage(response, model, 1)
        return InvoiceRead.model_validate_json(response.text)


def read_vijay_invoice(api_key, _mode, _context, files, model=None, high_detail=True):
    """Adapt the dedicated reader to the existing invoice normalization path."""
    if not api_key:
        raise ValueError('Vijay’s invoice scanner key is missing.')
    if len(files) != 1:
        raise ValueError('Scan one invoice per request.')
    model = model if model in ALLOWED_GEMINI_MODELS else DEFAULT_GEMINI_MODEL
    file = files[0]
    result = _read_once(file['data'], file['mime_type'], model, api_key)
    for row in result.rows:
        # The existing classifier is authoritative. An inconsistent total
        # makes the quantities reviewable instead of silently saving a partial sum.
        cases, jars = product_quantities(row.items)
        if cases is not None and row.printed_qty_total is not None and not math.isclose(
            cases + jars, row.printed_qty_total, rel_tol=0, abs_tol=0.01,
        ):
            row.items = []
    return result, model
