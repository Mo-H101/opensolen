import sqlite3

from app.core.config import settings
from app.database.sqlite_tuning import open_tuned_sqlite_connection


def get_connection() -> sqlite3.Connection:
    return open_tuned_sqlite_connection(settings.database_path, initialize_fresh=True)
