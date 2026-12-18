"""Reload the tab handler that refreshes other views after an expense save."""
from importlib import reload

from . import tab_persistence

tab_persistence_script = reload(tab_persistence).tab_persistence_script
