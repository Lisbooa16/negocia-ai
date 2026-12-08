from uuid import UUID, uuid4

import pytest
from rest_framework.test import APIClient

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditReader
from modules.tenancy.infrastructure.django.models import Creditor

pytestmark = pytest.mark.django_db


def request_event(response):
    return AuditEvent.objects.get(correlation_id=UUID(response["X-Correlation-ID"]))


def test_duplicate_after_rollback_visible_only_to_authorized_tenant(world, login_client):
    a, b, users, rows = world
    client = login_client(users["ma"])
    before = Creditor.objects.filter(tenant_id=a.id).count()
    response = client.post(
        f"/api/v1/tenants/{a.id}/creditors/",
        {
            "external_reference": rows["a"][0].external_reference,
            "legal_name": "Synthetic duplicate",
        },
        format="json",
    )
    assert response.status_code == 409
    assert Creditor.objects.filter(tenant_id=a.id).count() == before
    event = request_event(response)
    assert event.action == "creditor.create" and event.outcome == "DENIED"
    assert event.reason_code == "DUPLICATE_RESOURCE"
    assert event.tenant_id == a.id and event.actor_id == users["ma"].id
    assert event.target_id is None and event.target_type is None
    history = client.get(f"/api/v1/tenants/{a.id}/audit-events/?outcome=DENIED").json()
    assert [row["id"] for row in history["results"]] == [str(event.id)]
    other = (
        login_client(users["mb"]).get(f"/api/v1/tenants/{b.id}/audit-events/?outcome=DENIED").json()
    )
    assert other["results"] == []


@pytest.mark.parametrize("method", ["get", "patch"])
def test_missing_and_external_creditor_keep_authorized_scope_without_external_target(
    world, login_client, method
):
    a, _, users, rows = world
    client = login_client(users["ma"])
    responses = []
    for target in (uuid4(), rows["b"][0].id):
        url = f"/api/v1/tenants/{a.id}/creditors/{target}/"
        response = (
            client.get(url)
            if method == "get"
            else client.patch(url, {"legal_name": "Changed"}, format="json")
        )
        assert response.status_code == 404
        responses.append(response.json())
        event = request_event(response)
        assert (
            event.action == "access.denied"
            and event.reason_code == "RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE"
        )
        assert event.tenant_id == a.id and event.actor_id == users["ma"].id
        assert event.target_id is None and event.target_type is None
        assert str(target) not in str(event.metadata)
    assert responses[0] == responses[1]
    assert Creditor.objects.get(pk=rows["b"][0].id).legal_name == rows["b"][0].legal_name


def test_authorized_context_never_leaks_to_next_unauthorized_request(world, login_client):
    a, b, users, _ = world
    client = login_client(users["ma"])
    first = client.get(f"/api/v1/tenants/{a.id}/creditors/{uuid4()}/")
    assert request_event(first).tenant_id == a.id
    second = client.get(f"/api/v1/tenants/{b.id}/creditors/{uuid4()}/")
    assert second.status_code == 403
    event = request_event(second)
    assert event.tenant_id is None and event.target_id is None
    assert not AuditEvent.objects.filter(tenant_id=b.id, outcome="DENIED").exists()


@pytest.mark.parametrize("status", [200, 400, 403, 405, 503])
def test_audit_success_and_errors_are_never_cached(world, login_client, monkeypatch, status):
    a, _, users, _ = world
    client = APIClient(enforce_csrf_checks=True) if status == 403 else login_client(users["ma"])
    url = f"/api/v1/tenants/{a.id}/audit-events/"
    if status == 503:

        def unavailable(*args, **kwargs):
            raise AuditUnavailableError("synthetic unavailable")

        monkeypatch.setattr(DjangoAuditReader, "list_page", unavailable)
    if status == 400:
        url += "?limit=0"
    response = client.patch(url, {}, format="json") if status == 405 else client.get(url)
    assert response.status_code == status
    directives = {item.strip() for item in response["Cache-Control"].split(",")}
    assert {"no-cache", "no-store", "must-revalidate", "private", "max-age=0"} <= directives
    assert "Expires" in response
    UUID(response["X-Correlation-ID"])
