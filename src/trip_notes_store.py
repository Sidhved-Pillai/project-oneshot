"""Load the trip notes store schema on warm Streamlit deployments."""

from importlib import reload

from . import request_store

_request_store = reload(request_store)
RequestStore = _request_store.RequestStore
TRIP_NOTE_LIMIT = _request_store.TRIP_NOTE_LIMIT
