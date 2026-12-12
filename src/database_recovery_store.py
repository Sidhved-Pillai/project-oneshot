"""Load the store's shared-engine support on warm deployments."""
from importlib import reload

from . import request_store

_store = reload(request_store)
RequestStore = _store.RequestStore
database_url = _store.database_url
