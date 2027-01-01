"""Vijay/Andheri route normalization backed by the supplied trip master."""

import json
import re
from functools import lru_cache
from pathlib import Path


_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "vijay_delivery_addresses.json"
_CUSTOMER_SHORT_OVERRIDES = {
    "MUMC021438": "Panvel",  # The Forest Club Resort, Kiravali/Karjat
    "MUMC021442": "Panvel",  # Stonewater Resort and Spa, Salwad/Karjat
}
_NOISE = {
    "address", "and", "at", "dist", "district", "india", "maharashtra", "near",
    "no", "road", "shop", "state", "tal", "the",
}


def _tokens(value):
    return {
        token for token in re.findall(r"[a-z0-9]+", str(value or "").casefold())
        if len(token) > 1 and token not in _NOISE
    }


def _display_short(value):
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    return value.title()


@lru_cache(maxsize=1)
def _master_rows():
    with _DATA_FILE.open(encoding="utf-8") as source:
        return json.load(source)


def canonical_vijay_location(value, *, origin=False):
    """Return the master-file short address when a full address is recognizable.

    Conservative token coverage prevents a bare city such as ``Palghar`` from
    being matched to an arbitrary customer that happens to share that city.
    """
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    if not original:
        return ""
    tokens = _tokens(original)

    # Operationally the Neelam/Vasai compound is reported under Vasai even
    # when the printed postal address includes Palghar district. The vision
    # extractor sometimes returns only that postal district, so normalize that
    # shortened origin too.
    if origin and (("neelam" in tokens and "compound" in tokens) or tokens == {"palghar"}):
        return "Vasai"

    # Customer codes are the strongest link to the supplied master. They avoid
    # mistaking a postal district (for example Palghar) for the route locality.
    compact = re.sub(r"[^a-z0-9]", "", original.casefold())
    for customer_code, short_address in _CUSTOMER_SHORT_OVERRIDES.items():
        if customer_code.casefold() in compact:
            return short_address
    for row in _master_rows():
        if any(
            re.sub(r"[^a-z0-9]", "", str(code).casefold()) in compact
            for code in row.get("customer_codes", []) if code
        ):
            return _display_short(row["short_address"])

    best = (0.0, "")
    for row in _master_rows():
        address_tokens = _tokens(row["full_address"])
        identity_tokens = address_tokens | _tokens(row["name"])
        for code in row.get("customer_codes", []):
            identity_tokens |= _tokens(code)
        overlap = len(tokens & identity_tokens)
        if overlap < 3:
            continue
        coverage = overlap / max(1, min(len(tokens), len(identity_tokens)))
        address_coverage = len(tokens & address_tokens) / max(1, min(len(tokens), len(address_tokens)))
        score = max(coverage, address_coverage)
        if score > best[0]:
            best = (score, row["short_address"])
    return _display_short(best[1]) if best[0] >= 0.62 else original


_ADDRESS_PART = re.compile(
    r'\b(?:building|bldg|warehouse|house|shop|plot|floor|road|highway|near|sector|gstin|'
    r'private limited|pvt\.? ltd|pin code|industrial estate|industrial park)\b',
    re.IGNORECASE,
)
_POSTAL_SUFFIX = re.compile(
    r'(?:[,\s]+(?:maharashtra|gujarat|india|mh|gj|ind|\d{6})\b)+[,.\s]*$', re.IGNORECASE,
)


def is_short_location(value):
    text = str(value or '').strip()
    return bool(
        re.fullmatch(r"[A-Za-z][A-Za-z .'-]{0,35}", text)
        and len(text.split()) <= 4
        and not _ADDRESS_PART.search(text)
        and not re.search(r'\b(?:and|or|unknown|unreadable)\b', text, re.IGNORECASE)
        and text.casefold() not in {'maharashtra', 'gujarat', 'india', 'mh', 'gj'}
    )


def short_invoice_location(value, *, origin=False):
    """Resolve a single locality or leave it for review if only an address is available."""
    if not value:
        return ''
    trimmed = _POSTAL_SUFFIX.sub('', str(value).strip()).strip(' ,.-')
    if is_short_location(trimmed):
        return _display_short(trimmed)
    resolved = canonical_vijay_location(value, origin=origin)
    return _display_short(resolved) if is_short_location(resolved) else ''
