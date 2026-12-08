import pytest


@pytest.fixture
def dependency_probe(monkeypatch):
    """Simulate only the health endpoint's infrastructure boundary."""
    from unittest.mock import MagicMock

    cursor = MagicMock()
    cursor.fetchone.return_value = (1,)
    cursor_context = MagicMock()
    cursor_context.__enter__.return_value = cursor
    cache = MagicMock()
    cache.get.return_value = "ok"
    monkeypatch.setattr("config.health.connection.cursor", lambda: cursor_context)
    monkeypatch.setattr("config.health.cache", cache)
    return cursor, cache
