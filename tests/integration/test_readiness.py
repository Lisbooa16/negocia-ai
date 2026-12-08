import time
from uuid import uuid4
from unittest.mock import patch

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


@pytest.mark.parametrize("dependency", ["config.health.connection.cursor", "config.health.cache.set", "config.health.cache.get"])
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
