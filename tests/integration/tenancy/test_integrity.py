import sqlite3
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import psycopg
import pytest
from django.db import IntegrityError

from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation


@pytest.mark.parametrize(
    "error_type,constraint,expected",
    [
        (psycopg.errors.UniqueViolation, "expected_unique", True),
        (psycopg.errors.UniqueViolation, "other_unique", False),
        (psycopg.errors.CheckViolation, "expected_unique", False),
    ],
)
def test_postgres_constraint_diagnostics(error_type, constraint, expected):
    cause = error_type("Synthetic violation")
    error = IntegrityError("Synthetic wrapper")
    error.__cause__ = cause
    with patch.object(
        error_type,
        "diag",
        new_callable=PropertyMock,
        return_value=SimpleNamespace(constraint_name=constraint),
    ):
        assert is_unique_violation(error, "expected_unique", "unused.column") is expected


@pytest.mark.parametrize("kind", ["matching_unique", "other_columns", "check"])
def test_sqlite_fallback_requires_unique_code_and_exact_columns(kind):
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE sample (value TEXT UNIQUE, amount INTEGER CHECK(amount > 0))"
        )
        database.execute("INSERT INTO sample VALUES ('first', 1)")
        with pytest.raises(sqlite3.IntegrityError) as raised:
            database.execute(
                "INSERT INTO sample VALUES (?, ?)",
                ("second", 0) if kind == "check" else ("first", 1),
            )
    error = IntegrityError("Synthetic wrapper")
    error.__cause__ = raised.value
    columns = "sample.other" if kind == "other_columns" else "sample.value"
    assert is_unique_violation(error, "unused_constraint", columns) is (kind == "matching_unique")
