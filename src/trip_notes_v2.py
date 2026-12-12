"""Load the fragment-based notes controls and store on warm deployments."""
from importlib import reload

from . import request_store, trip_notes_ui

RequestStore = reload(request_store).RequestStore
_ui = reload(trip_notes_ui)
render_trip_note_control = _ui.render_trip_note_control
trip_note_styles = _ui.trip_note_styles
