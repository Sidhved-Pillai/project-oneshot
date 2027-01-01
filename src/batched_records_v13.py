"""Refresh Records filters after reducing Vijay's filter set."""
from importlib import reload

from . import batched_records

_filters = reload(batched_records)
render_filters = _filters.render_filters
filter_identifiers = _filters.filter_identifiers
