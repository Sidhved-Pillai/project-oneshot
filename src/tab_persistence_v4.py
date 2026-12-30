"""Refresh the tab handler for on-demand reports."""
from importlib import reload

from . import tab_persistence

tab_persistence_script = reload(tab_persistence).tab_persistence_script
