from io import BytesIO
import math

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from .invoice_display import dtr_invoice_text


DTR_REVIEW_COLUMNS = [
    "Sr No.", "Branch", "Compnay Name", "Date", "Driver Name", "Vehicle No.", "Vehicle Type",
    "Own/Outside Veh.", "From", "LR No.", "Invoice No.", "Customer Name", "To",
    "Revenue", "Transporter Freight",
    "RTGS ADVANCE", "Cash Adv.", "UPI", "Diesel Pump Name", "Diesel Qty", "Diesel Rate",
    "Diesel Adv.", "Billtee", "Total Adv.", "Balance Amt.", "Payment",
    "Toll Expense", "Repairs & Maintenance",
    "Benificiary Name", "Transporter Name", "Veh Placed by", "LR Status",
    "Received Date", "Remark",
]
OPTIONAL_TRIP_COLUMNS = ["Unloading Expense", "Case", "Jar"]
DTR_REVIEW_COLUMNS += OPTIONAL_TRIP_COLUMNS
OPERATIONAL_DTR_COLUMNS = [column for column in DTR_REVIEW_COLUMNS if column not in ["Review Notes", *OPTIONAL_TRIP_COLUMNS]]
SHYAM_REMARKS = "Shyam's Remarks"
EXPORT_NAMES = {"Compnay Name": "Company Name", "UPI": "UPI "}


def edited_dtr_frame(display_frame):
    """Restore internal DTR columns after users edit the readable preview."""
    columns = [*DTR_REVIEW_COLUMNS, SHYAM_REMARKS] if SHYAM_REMARKS in display_frame else DTR_REVIEW_COLUMNS
    return display_frame.rename(columns={"Company Name": "Compnay Name"}).reindex(columns=columns)


def export_operational_dtr(df):
    output = BytesIO()
    extra = [column for column in OPTIONAL_TRIP_COLUMNS
             if column in df and df[column].fillna('').ne('').any()]
    if SHYAM_REMARKS in df:
        extra.append(SHYAM_REMARKS)
    safe = df.reindex(columns=[*OPERATIONAL_DTR_COLUMNS, *extra]).copy()
    safe['Invoice No.'] = safe['Invoice No.'].map(dtr_invoice_text)
    safe = safe.rename(columns=EXPORT_NAMES)
    date_columns = ["Date", "Received Date"]
    for column in date_columns:
        safe[column] = pd.to_datetime(safe[column], errors="coerce").dt.date
    workbook = Workbook(write_only=True)
    ws = workbook.create_sheet("DTR")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(safe.columns))}{len(safe) + 1}"
    fill = PatternFill("solid", fgColor="1F4E78")
    font = Font(color="FFFFFF", bold=True)
    header_alignment = Alignment(horizontal="center", vertical="center")
    note_alignment = Alignment(wrap_text=True, vertical="top")
    text_columns = {"Vehicle No.", "LR No.", "Invoice No.", "Bill No."}
    formats = []
    headers = []
    for index, name in enumerate(safe.columns, 1):
        longest = max((len(str(value)) for value in safe[name] if value is not None), default=0)
        ws.column_dimensions[get_column_letter(index)].width = min(max(max(len(name), longest) + 2, 11), 35)
        formats.append("dd-mm-yyyy" if name in date_columns else "@" if name in text_columns else None)
        cell = WriteOnlyCell(ws, value=name)
        cell.font, cell.fill, cell.alignment = font, fill, header_alignment
        headers.append(cell)
    ws.append(headers)
    for values in safe.itertuples(index=False, name=None):
        cells = []
        for name, fmt, value in zip(safe.columns, formats, values):
            if not pd.api.types.is_scalar(value):
                value = str(value)
            if pd.isna(value):
                value = None
            elif isinstance(value, float) and math.isinf(value):
                value = str(value)
            if name == SHYAM_REMARKS or (fmt and value is not None):
                cell = WriteOnlyCell(ws, value=value)
                if name == SHYAM_REMARKS:
                    if value is not None:
                        cell.data_type = "s"
                    cell.alignment = note_alignment
                else:
                    cell.number_format = fmt
                cells.append(cell)
            else:
                cells.append(value)
        ws.append(cells)
    workbook.save(output)
    return output.getvalue()
