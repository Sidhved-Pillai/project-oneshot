"""Refresh the versioned trip snapshot store on warm deployments."""
from importlib import reload
from . import request_store

_store = reload(request_store)
RequestStore = _store.RequestStore
database_url = _store.database_url
