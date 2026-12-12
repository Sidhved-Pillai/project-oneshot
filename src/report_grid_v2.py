"""Refresh read-only report column values on warm deployments."""
from importlib import reload

from . import report_grid

report_editor = reload(report_grid).report_editor
