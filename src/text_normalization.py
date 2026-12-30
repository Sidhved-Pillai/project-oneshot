import re
from difflib import SequenceMatcher
from functools import lru_cache
from .company_brands import saint_gobain_brand


COMMON_PLACES = (
    "Alandi", "Andheri", "Baroda", "Bhiwandi", "Indore", "Jhagadia", "Kamshet",
    "Kolhapur", "Kudus", "Mundhwa", "Pune", "Solapur", "Talegaon", "Thane",
    "Vadodara", "Vasai", "Wada", "Wagholi",
)


@lru_cache(maxsize=8192)
def _comparison(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _closest(value, candidates, threshold=0.84):
    source = _comparison(value)
    if not source:
        return ""
    usable = tuple(filter(None, (str(candidate or "").strip() for candidate in candidates)))
    return _closest_normalized(source, usable, threshold)


@lru_cache(maxsize=32)
def _candidate_index(candidates):
    normalized = tuple((_comparison(candidate), candidate) for candidate in candidates)
    exact = {}
    for key, candidate in normalized:
        exact.setdefault(key, candidate)
    return exact, normalized


@lru_cache(maxsize=4096)
def _closest_normalized(source, candidates, threshold):
    exact, normalized = _candidate_index(candidates)
    if source in exact:
        return exact[source]
    score, candidate = max(((SequenceMatcher(None, source, key).ratio(), name)
                            for key, name in normalized), default=(0, ""))
    return candidate if score >= threshold else ""


def canonical_company(value, known=()):
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    comparison = _comparison(original)
    if not comparison:
        return ""
    brand = saint_gobain_brand(original)
    if brand:
        return brand
    if comparison == "sg":
        return "Saint-Gobain India Private Limited"
    if SequenceMatcher(None, " ".join(comparison.split()[:2]), "saint gobain").ratio() >= 0.78:
        return "Saint-Gobain India Private Limited"
    return _closest(original, known, 0.88) or original


def canonical_location(value, known=()):
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    if not original:
        return ""
    match = _closest(original, COMMON_PLACES, 0.82) or _closest(original, known, 0.88)
    if match:
        return match
    # Preserve detailed addresses, while making simple place names readable.
    return original.title() if re.fullmatch(r"[A-Za-z ]+", original) else original


def canonical_branch(value):
    """Return the corrected branch label, including legacy spelling aliases."""
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    return "Vadodara" if _comparison(original) in {"vadodra", "vadodara"} else original


def canonical_ownership(value):
    """Normalize verbose ownership labels used by imported master sheets."""
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    comparison = _comparison(original)
    if comparison.startswith("outside"):
        return "Outside"
    if comparison.startswith("own"):
        return "Own"
    return original


def canonical_vehicle_capacity(value):
    original = re.sub(r"\s+", " ", str(value or "")).strip()
    match = re.search(r"\b0*(\d{1,3})\s*(?:M\s*T|TONS?)\b", original, re.I)
    return f"{int(match.group(1))} MT" if match else original.upper()


def plain_remark(*parts):
    text = " ".join(str(part or "") for part in parts)
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 ]", " ", text)).strip()
