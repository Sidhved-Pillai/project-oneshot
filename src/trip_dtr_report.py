from io import BytesIO

import pandas as pd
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
    with pd.ExcelWriter(output, engine="openpyxl", date_format="DD-MM-YYYY") as writer:
        safe.to_excel(writer, index=False, sheet_name="DTR")
        ws = writer.book["DTR"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        fill = PatternFill("solid", fgColor="1F4E78")
        for cell in ws[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
        text_columns = {"Vehicle No.", "LR No.", "Invoice No.", "Bill No."}
        for index, name in enumerate(safe.columns, 1):
            letter = get_column_letter(index)
            lengths = [len(name)] + [len(str(value)) if value is not None else 0 for value in safe[name]]
            ws.column_dimensions[letter].width = min(max(max(lengths, default=0) + 2, 11), 35)
            for cell in ws[letter][1:]:
                if name in date_columns and cell.value is not None:
                    cell.number_format = "dd-mm-yyyy"
                elif name == SHYAM_REMARKS:
                    if cell.value is not None:
                        cell.data_type = "s"
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
                elif name in text_columns:
                    cell.number_format = "@"
    return output.getvalue()
