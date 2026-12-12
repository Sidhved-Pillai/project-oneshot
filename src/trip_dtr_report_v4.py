"""Load the DTR preview and workbook layout with Shyam's Remarks."""
from importlib import reload

from . import trip_dtr_report

_report = reload(trip_dtr_report)
DTR_REVIEW_COLUMNS = _report.DTR_REVIEW_COLUMNS
SHYAM_REMARKS = _report.SHYAM_REMARKS
edited_dtr_frame = _report.edited_dtr_frame
export_operational_dtr = _report.export_operational_dtr
