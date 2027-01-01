"""Kill-Bill product-row quantity rules for Bisleri invoices."""
import math
import re

from .invoice_numbers import normalized_invoice_numbers, verified_bisleri_invoice_numbers


def case_jar_totals(items):
    cases = jars = 0.0
    found = False
    for item in items or []:
        item = item.model_dump() if hasattr(item, 'model_dump') else item
        if not isinstance(item, dict):
            continue
        description = str(item.get('description') or '').strip()
        value = item.get('quantity') if item.get('quantity') is not None else item.get('qty')
        match = re.search(r'[-+]?\d*\.?\d+', str(value or '').replace(',', ''))
        if not description or re.fullmatch(r"(?:grand\s+|sub\s*)?total(?:\s+qty)?", description, re.I) or not match:
            continue
        quantity = float(match.group())
        if not math.isfinite(quantity) or quantity < 0:
            continue
        found = True
        if re.search(r'(?<![\d.])20(?:\.0+)?[\s.\-]*(?:LIT(?:RE|ER)S?|LTRS?|L)(?:\b|(?=JAR))', description.upper()):
            jars += quantity
        else:
            cases += quantity
    return (cases, jars) if found else (None, None)


def bisleri_invoice_candidates(row):
    """Use a printed Bisleri issuer or a verified Bisleri invoice number."""
    explicit = normalized_invoice_numbers([*row.invoice_numbers, row.invoice_number])
    verified = verified_bisleri_invoice_numbers(explicit or [row.lr_invoice_number])
    if verified:
        return verified
    if re.search(r"\bbisleri\b", row.company_name, re.IGNORECASE):
        return explicit
    return []


def is_bisleri_invoice(row):
    return bool(re.search(r"\bbisleri\b", row.company_name, re.IGNORECASE) or bisleri_invoice_candidates(row))


def bisleri_invoice_quantities(rows, invoice_numbers):
    """Pair each distinct Bisleri invoice with the quantities read from that invoice."""
    quantities = {}
    for row in rows:
        candidates = bisleri_invoice_candidates(row)
        if len(candidates) != 1:
            continue
        invoice = candidates[0]
        key = invoice.upper()
        totals = case_jar_totals(row.items)
        if key not in quantities or quantities[key][1:] == (None, None):
            quantities[key] = (invoice, *totals)
    if len(quantities) < 2 or not set(verified_bisleri_invoice_numbers(invoice_numbers)) <= quantities.keys():
        return []
    return list(quantities.values())
