"""Make the shared-checkout app snapshot available on warm deployments."""

from importlib import reload

from . import app_database

_database = reload(app_database)
app_database_engine = _database.app_database_engine
app_database_url = _database.app_database_url
load_database_snapshot = _database.load_database_snapshot
log_database_startup_failure = _database.log_database_startup_failure
