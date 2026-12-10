from pathlib import Path

import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        kind = "unit" if "unit" in item.path.parts else "integration"
        item.add_marker(getattr(pytest.mark, kind))


@pytest.fixture
def source_root():
    """Repository sources; fixtures contain only synthetic data."""
    return Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def assert_historical_rows():
    """Compare every field that exists at a downgraded schema; full rows after upgrade."""

    def check(models, expected, targets):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        apps = executor.loader.project_state(list(executor.loader.applied_migrations)).apps
        for model, rows in zip(models, expected, strict=True):
            historical = apps.get_model(model._meta.app_label, model._meta.model_name)
            fields = {field.attname for field in historical._meta.concrete_fields}
            assert list(historical.objects.order_by("pk").values()) == [
                {key: value for key, value in row.items() if key in fields} for row in rows
            ]

    return check
