"""Load invoice-first duplicate review on warm deployments."""
from importlib import reload

from . import entry_duplicate_ui

_ui = reload(entry_duplicate_ui)
REVIEW_KEY = _ui.REVIEW_KEY
review_entry_duplicates = _ui.review_entry_duplicates
