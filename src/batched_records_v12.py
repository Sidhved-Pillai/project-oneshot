"""Refresh Records filters that build expense choices only when needed."""
import importlib
from . import company_catalog, batched_records

importlib.reload(company_catalog)
_module = importlib.reload(batched_records)
render_filters = _module.render_filters
filter_identifiers = _module.filter_identifiers
