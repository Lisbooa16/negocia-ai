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
