"""Excel export for rendered P&L rows."""

from io import BytesIO

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def export_pnl_rows(rows, start_date, end_date):
    frame = pd.DataFrame(rows)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="P&L", startrow=2)
        ws = writer.book["P&L"]
        ws["A1"] = f"Profit & Loss | {start_date:%d-%m-%Y} to {end_date:%d-%m-%Y}"
        ws["A1"].font = Font(size=14, bold=True, color="17324D")
        final_column = max(2, len(frame.columns))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=final_column)
        fill = PatternFill("solid", fgColor="0F766E")
        for cell in ws[3]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = fill
            cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(1)].width = 20
        for column_index in range(2, final_column + 1):
            ws.column_dimensions[get_column_letter(column_index)].width = 18
            for row_index in range(4, ws.max_row + 1):
                ws.cell(row=row_index, column=column_index).number_format = '₹#,##,##0.00;[Red]-₹#,##,##0.00'
    return output.getvalue()
