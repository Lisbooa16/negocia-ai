import time
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import connection


@pytest.mark.django_db
def test_readiness(client):
    response = client.get("/health/ready/")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        assert cursor.fetchone() == (1,)
    if connection.vendor == "postgresql":
        assert connection.settings_dict["NAME"].startswith("test_")


@pytest.mark.parametrize(
    "dependency",
    ["config.health.connection.cursor", "config.health.cache.set", "config.health.cache.get"],
)
@pytest.mark.django_db
def test_dependency_failure(client, dependency):
    with patch(dependency, side_effect=RuntimeError("private credentials")):
        response = client.get("/health/ready/")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
        assert client.get("/health/live/").status_code == 200


def test_cache_expiration():
    key = f"integration:{uuid4().hex}"
    try:
        cache.set(key, "value", timeout=1)
        assert cache.get(key) == "value"
        time.sleep(1.1)
        assert cache.get(key) is None
    finally:
        cache.delete(key)


def test_readiness_rejects_post(client):
    assert client.post("/health/ready/").status_code == 405


@pytest.mark.parametrize("failure", [None, "database-result", "cache-result", "cache-delete"])
def test_readiness_probe_results(client, dependency_probe, failure):
    cursor, probe_cache = dependency_probe
    if failure == "database-result":
        cursor.fetchone.return_value = (0,)
    elif failure == "cache-result":
        probe_cache.get.return_value = None
    elif failure == "cache-delete":
        probe_cache.delete.side_effect = RuntimeError("synthetic failure")
    response = client.get("/health/ready/")
    assert response.status_code == (200 if failure is None else 503)
    assert response.json() == {"status": "ready" if failure is None else "unavailable"}
    if failure != "database-result":
        probe_cache.delete.assert_called_once()
