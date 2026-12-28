"""Identify historical DTR imports that enter RTGS only through Ledger requests."""

SHYAM_HISTORY_BATCH = 'shyam-dtr-apr-aug-2026'


def is_historical_dtr_import(record):
    """Historical DTR advances never create standalone RTGS report rows."""
    return record.get('batch_id') == SHYAM_HISTORY_BATCH
