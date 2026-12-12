"""Load workbook publishing with duplicate review on warm deployments."""
from importlib import reload

from . import vijay_workbook_ui

render_workbook = reload(vijay_workbook_ui).render_workbook
