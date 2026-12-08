import sqlite3

import psycopg
from django.db import IntegrityError


def is_unique_violation(error: IntegrityError, constraint: str, sqlite_columns: str) -> bool:
    """Match the driver diagnostic, never infer a cause from current table contents."""
    cause = error.__cause__
    if isinstance(cause, psycopg.Error):
        return cause.sqlstate == "23505" and cause.diag.constraint_name == constraint
    if isinstance(cause, sqlite3.IntegrityError):
        return (
            cause.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE
            and str(cause) == f"UNIQUE constraint failed: {sqlite_columns}"
        )
    return False
