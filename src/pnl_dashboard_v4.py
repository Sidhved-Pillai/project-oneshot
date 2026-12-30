"""Refresh on-demand P&L dashboard details on warm deployments."""
import importlib
from . import pnl_dashboard
render_pnl_dashboard = importlib.reload(pnl_dashboard).render_pnl_dashboard
