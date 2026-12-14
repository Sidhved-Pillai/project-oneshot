"""Bisleri delivery challan identification for New Entry."""
import re


BISLERI_COMPANY = "Bisleri International Private Limited"


def contains_ton_invoice(value):
    """Recognize a printed TON identifier in a single or combined invoice field."""
    return any(
        re.fullmatch(r"TON[A-Z0-9/-]*\d[A-Z0-9/-]*", re.sub(r"\s+", "", part), re.I)
        for part in re.split(r"\s+/\s+|[,;\n]+", str(value or ""))
    )
