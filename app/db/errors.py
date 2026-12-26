import sqlite3

from sqlalchemy.exc import OperationalError

_MYSQL_RETRYABLE_LOCK_CODES = {1205, 1213}


def is_sqlite_busy(error: OperationalError) -> bool:
    """Recognize base and extended SQLite lock codes without matching error text."""
    code = getattr(error.orig, "sqlite_errorcode", None)
    return isinstance(code, int) and (code & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def is_db_busy(error: OperationalError) -> bool:
    """Recognize transient lock/deadlock errors on SQLite or MySQL."""
    if is_sqlite_busy(error):
        return True
    args = getattr(error.orig, "args", ())
    return bool(args) and isinstance(args[0], int) and args[0] in _MYSQL_RETRYABLE_LOCK_CODES
