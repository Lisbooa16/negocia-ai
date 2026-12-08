import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse


def test_liveness_without_database(client, monkeypatch):
    from django.db.backends.base.base import BaseDatabaseWrapper

    def reject_connection(*args, **kwargs):
        raise AssertionError("Liveness must not connect to a database")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", reject_connection)
    response = client.get("/health/live/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_liveness_rejects_post(client):
    assert client.post("/health/live/").status_code == 405


def test_openapi(client):
    response = client.get(reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json")
    assert response.status_code == 200
    assert response.json()["info"]["version"] == "1.0.0"
    assert client.get("/api/v1/docs/").status_code == 200


def test_swagger_csrf_header_matches_schema(client):
    schema = client.get(reverse("schema"), HTTP_ACCEPT="application/vnd.oai.openapi+json").json()
    parameters = schema["paths"]["/api/v1/auth/login/"]["post"]["parameters"]
    csrf_headers = [p["name"] for p in parameters if p["name"].lower() == "x-csrftoken"]
    assert csrf_headers == ["X-CSRFTOKEN"]
    docs = client.get("/api/v1/docs/").content.decode()
    assert 'request.headers["X-CSRFTOKEN"]' in docs


@pytest.mark.django_db
def test_custom_user_initial_migration():
    user = get_user_model().objects.create_user(username="bootstrap", password="test-password")
    user.refresh_from_db()
    assert user._meta.app_label == "identity"
    assert user.check_password("test-password")
