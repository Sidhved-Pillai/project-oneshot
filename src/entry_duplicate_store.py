"""Load the transaction-backed entry duplicate review on warm deployments."""
from importlib import reload

from . import audit_view, request_store

reload(audit_view)
RequestStore = reload(request_store).RequestStore
