"""Reload indexed, bounded-concurrency Match LR on warm deployments."""
from importlib import reload
from . import vijay_lr_matching, vijay_lr_ui

reload(vijay_lr_matching)
_ui = reload(vijay_lr_ui)
render_match_lr = _ui.render_match_lr
