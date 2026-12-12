"""Refresh changed DTR remarks when the report tab is opened."""
from importlib import reload

from . import tab_persistence

tab_persistence_script = reload(tab_persistence).tab_persistence_script
