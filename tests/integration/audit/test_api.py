from uuid import UUID, uuid4

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from rest_framework.test import APIClient

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.infrastructure.django.models import Tenant

pytestmark = pytest.mark.django_db
PASSWORD = "synthetic-password-739!"


def fail(self, event):
    raise AuditUnavailableError("synthetic failure")


@pytest.mark.parametrize(
    "name,target,expected",
    [
        ("ma", 0, 200),
        ("mb", 1, 200),
        ("oa", 0, 403),
        ("ma", 1, 403),
        ("super", 0, 403),
        ("disabled", 0, 403),
        ("none", 0, 403),
    ],
)
def test_permissions_and_isolation(world, login_client, name, target, expected):
    client = login_client(world[2][name])
    response = client.get(f"/api/v1/tenants/{world[target].id}/audit-events/")
    assert response.status_code == expected
    UUID(response["X-Correlation-ID"])
    if expected == 200:
        assert all(
            event["tenant_id"] == str(world[target].id) for event in response.json()["results"]
        )
        assert "actor_ref" not in response.content.decode()
        assert "metadata" not in response.content.decode()
    else:
        event = AuditEvent.objects.filter(action="access.denied").latest("occurred_at")
        assert event.tenant_id is None and event.target_id is None


@pytest.mark.parametrize(
    "query",
    [
        "unknown=x",
        "limit=0",
        "limit=101",
        "offset=-1",
        "action=arbitrary",
        "outcome=INVALID",
        "occurred_from=2026-01-01",
        "occurred_from=2026-02-01T00:00:00Z&occurred_to=2026-01-01T00:00:00Z",
    ],
)
def test_query_rejections(world, login_client, query):
    response = login_client(world[2]["ma"]).get(
        f"/api/v1/tenants/{world[0].id}/audit-events/?{query}"
    )
    assert response.status_code == 400


@pytest.mark.parametrize("method", ["patch", "put", "delete"])
def test_no_mutation_endpoints(world, login_client, method):
    client = login_client(world[2]["ma"])
    response = getattr(client, method)(
        f"/api/v1/tenants/{world[0].id}/audit-events/", {}, format="json"
    )
    assert response.status_code == 405


def test_revocation_and_suspension(world, login_client):
    a, _, users, _ = world
    client = login_client(users["ma"])
    Membership.objects.filter(user=users["ma"], tenant_id=a.id).update(status="INACTIVE")
    url = f"/api/v1/tenants/{a.id}/audit-events/"
    assert client.get(url).status_code == 403
    Membership.objects.filter(user=users["ma"], tenant_id=a.id).update(status="ACTIVE")
    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    assert client.get(url).status_code == 403


def test_anonymous_and_correlation(world):
    client = APIClient(enforce_csrf_checks=True)
    supplied = str(uuid4())
    url = f"/api/v1/tenants/{world[0].id}/audit-events/"
    first = client.get(url, HTTP_X_CORRELATION_ID=supplied)
    second = client.get(url)
    assert first.status_code == 403
    assert first["X-Correlation-ID"] not in (supplied, second["X-Correlation-ID"])
    event = AuditEvent.objects.get(correlation_id=UUID(first["X-Correlation-ID"]))
    assert event.actor_id is None and event.tenant_id is None


def test_login_failure_publishes_no_session(world, real_redis, monkeypatch):
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    before = Session.objects.count()
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    response = client.post(
        "/api/v1/auth/login/",
        {"username": world[2]["ma"].username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 503
    assert Session.objects.count() == before
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert client.get("/api/v1/auth/me/").status_code == 403


def test_logout_revokes_when_audit_unavailable(world, login_client, monkeypatch):
    client = login_client(world[2]["ma"])
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    assert client.post("/api/v1/auth/logout/").status_code == 204
    assert not Session.objects.filter(session_key=key).exists()
    assert client.get("/api/v1/auth/me/").status_code == 403


def test_denial_remains_when_audit_unavailable(world, login_client, monkeypatch):
    client = login_client(world[2]["oa"])
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    assert client.get(f"/api/v1/tenants/{world[0].id}/audit-events/").status_code == 403


def test_csrf_and_invalid_login_events(world, real_redis):
    client = APIClient(enforce_csrf_checks=True)
    assert client.post("/api/v1/auth/login/", {}).status_code == 403
    assert AuditEvent.objects.filter(reason_code="CSRF_REJECTED", tenant_id=None).exists()
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": world[2]["ma"].username, "password": "incorrect"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 403
    event = AuditEvent.objects.get(action="auth.login")
    assert (
        event.reason_code == "INVALID_CREDENTIALS"
        and event.actor_id is None
        and event.tenant_id is None
    )


def test_filters_and_committed_login(world, login_client):
    a = world[0]
    client = login_client(world[2]["ma"])
    event = AuditEvent.objects.get(action="auth.login")
    assert (
        event.outcome == "SUCCESS"
        and event.actor_id == world[2]["ma"].id
        and event.tenant_id is None
    )
    response = client.get(
        f"/api/v1/tenants/{a.id}/audit-events/?action=tenant.create&outcome=SUCCESS&limit=1&offset=0&occurred_from=2020-01-01T00:00:00Z"
    )
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["results"][0]["action"] == "tenant.create"


def test_failed_relogin_invalidates_previous_session(world, login_client, monkeypatch):
    client = login_client(world[2]["ma"])
    previous = client.cookies[settings.SESSION_COOKIE_NAME].value
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    response = client.post(
        "/api/v1/auth/login/",
        {"username": world[2]["ma"].username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 503
    assert not Session.objects.filter(session_key=previous).exists()
    assert (
        not response.cookies.get(settings.SESSION_COOKIE_NAME)
        or response.cookies[settings.SESSION_COOKIE_NAME].value == ""
    )
    replay = APIClient(enforce_csrf_checks=True)
    replay.cookies[settings.SESSION_COOKIE_NAME] = previous
    assert replay.get("/api/v1/auth/me/").status_code == 403


def test_query_database_outage_returns_sanitized_503(world, login_client, monkeypatch, caplog):
    from django.db import OperationalError
    from django.db.models.query import QuerySet

    client = login_client(world[2]["ma"])
    original = QuerySet.count

    def unavailable(self):
        if self.model is AuditEvent:
            raise OperationalError("secret database detail")
        return original(self)

    monkeypatch.setattr(QuerySet, "count", unavailable)
    response = client.get(f"/api/v1/tenants/{world[0].id}/audit-events/")
    assert response.status_code == 503
    assert "secret database detail" not in caplog.text
    assert "secret database detail" not in response.content.decode()
    assert response["X-Correlation-ID"] in caplog.text
    assert not AuditEvent.objects.filter(action="creditor.update").exists()
