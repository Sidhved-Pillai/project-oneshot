"""Load the shared branch permissions for Records and entry duplicate review."""
from importlib import reload
from . import access_control

_access = reload(access_control)
LIMITED_RECORD_BRANCH = _access.LIMITED_RECORD_BRANCH
