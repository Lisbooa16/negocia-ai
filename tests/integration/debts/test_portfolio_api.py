from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .portfolio_helpers import create, creditor, url

pytestmark = pytest.mark.django_db


def test_flow_noop_audit_privacy(world, client_for, caplog):
    a, _, users = world
    parent = creditor(a)
    client = client_for(users["ma"])
    before = User.objects.count(), Membership.objects.count()
    response = client.post(
        url(a),
        {
            "creditor_id": str(parent.id),
            "external_reference": " PORTFOLIO-001 ",
            "name": " Carteira de crédito Á ",
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert set(data) == {
        "id",
        "creditor_id",
        "external_reference",
        "name",
        "status",
        "created_at",
        "updated_at",
    }
    assert data["name"] == "Carteira de crédito Á" and data["external_reference"] == "portfolio-001"
    assert before == (User.objects.count(), Membership.objects.count())
    event = AuditEvent.objects.get(action="portfolio.create", outcome="SUCCESS")
    assert event.target_type == "PORTFOLIO" and str(event.target_id) == data["id"]
    assert event.actor_id == users["ma"].pk and event.tenant_id == a.id
    assert str(event.correlation_id) == response["X-Correlation-ID"]
    row = Portfolio.objects.get(pk=data["id"])
    for private_response in (response, client.get(url(a)), client.get(url(a, row))):
        assert {"no-store", "private"} <= set(private_response["Cache-Control"].split(", "))
        assert private_response["X-Correlation-ID"]
    assert (
        client.patch(url(a, row), {"name": data["name"], "status": "ACTIVE"}, format="json").json()
        == data
    )
    assert not AuditEvent.objects.filter(action="portfolio.update").exists()
    response = client.patch(
        url(a, row), {"name": "Nova Carteira", "status": "INACTIVE"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["created_at"] == data["created_at"]
    assert AuditEvent.objects.filter(action="portfolio.update", outcome="SUCCESS").count() == 1
    assert client.patch(url(a, row), {"status": "ACTIVE"}, format="json").status_code == 200
    assert AuditEvent.objects.filter(action="portfolio.update", outcome="SUCCESS").count() == 2
    text = (
        str(list(AuditEvent.objects.filter(action__startswith="portfolio.").values())) + caplog.text
    )
    assert data["name"] not in text and data["external_reference"] not in text


@pytest.mark.parametrize(
    "label,status",
    [
        ("ma", 200),
        ("oa", 200),
        ("external", 403),
        ("super", 403),
        ("inactive", 403),
        ("disabled", 403),
        (None, 403),
    ],
)
def test_rbac(world, client_for, label, status):
    a, _, users = world
    row = create(a)
    client = client_for(users[label] if label else None)
    assert client.get(url(a)).status_code == status
    assert client.get(url(a, row)).status_code == status
    expected = 201 if label == "ma" else 403
    assert (
        client.post(
            url(a),
            {"creditor_id": str(row.creditor_id), "external_reference": "ref-new", "name": "Nome"},
            format="json",
        ).status_code
        == expected
    )
    assert client.patch(url(a, row), {"name": "Outro"}, format="json").status_code == (
        200 if label == "ma" else 403
    )


def test_csrf_suspension_and_global_denial(world, client_for):
    a, b, users = world
    row = create(a)
    client = client_for(users["ma"], csrf=False)
    assert client.patch(url(a, row), {"status": "INACTIVE"}, format="json").status_code == 403
    assert client.post(url(a), {}, format="json").status_code == 403
    client = client_for(users["ma"])
    assert client.get(url(b)).status_code == 403
    assert AuditEvent.objects.filter(
        action="access.denied", tenant_id=None, outcome="DENIED"
    ).exists()
    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    for response in (
        client.get(url(a)),
        client.get(url(a, row)),
        client.patch(url(a, row), {"name": "Nome"}, format="json"),
        client.post(url(a), {}, format="json"),
    ):
        assert response.status_code == 403


@pytest.mark.parametrize(
    "field", ["id", "tenant_id", "status", "created_at", "updated_at", "unknown"]
)
def test_forbidden_create_fields(world, client_for, field):
    a, _, users = world
    parent = creditor(a)
    data = {
        "creditor_id": str(parent.id),
        "external_reference": "ref",
        "name": "Nome",
        field: "forbidden",
    }
    assert client_for(users["ma"]).post(url(a), data, format="json").status_code == 400
    assert not Portfolio.objects.exists()


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"creditor_id": str(uuid4())},
        {"tenant_id": str(uuid4())},
        {"external_reference": "ref"},
        {"id": str(uuid4())},
        {"created_at": "2026-01-01"},
        {"updated_at": "2026-01-01"},
        {"unknown": True},
        {"status": "ARCHIVED"},
        {"name": None},
        {"status": None},
        {"name": " "},
        {"name": "Nome\n"},
        {"name": 123},
        {"name": "a" * 256},
    ],
)
def test_invalid_patch_atomic(world, client_for, changes):
    a, _, users = world
    row = create(a)
    assert client_for(users["ma"]).patch(url(a, row), changes, format="json").status_code == 400
    assert Portfolio.objects.get(pk=row.id).name == row.name
    assert not AuditEvent.objects.filter(action="portfolio.update", outcome="SUCCESS").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"creditor_id": "bad"},
        {"creditor_id": None},
        {"name": " "},
        {"name": "Nome\n"},
        {"name": 123},
        {"external_reference": "a b"},
        {"external_reference": "ß"},
        {"external_reference": "a" * 101},
        {"name": "a" * 256},
    ],
)
def test_invalid_create(world, client_for, changes):
    a, _, users = world
    parent = creditor(a)
    data = {"creditor_id": str(parent.id), "external_reference": "ref", "name": "Nome", **changes}
    assert client_for(users["ma"]).post(url(a), data, format="json").status_code == 400
    assert not Portfolio.objects.exists()


def test_scope_and_duplicates(world, client_for):
    a, b, users = world
    parent, other, foreign = creditor(a), creditor(a), creditor(b)
    row, external = create(a, parent), create(b, foreign)
    client = client_for(users["ma"])
    for method in (
        client.get,
        lambda path: client.patch(path, {"name": "Proibido"}, format="json"),
    ):
        responses = [
            method(url(a, SimpleNamespace(id=value))) for value in (external.id, uuid4(), "invalid")
        ]
        assert [r.status_code for r in responses] == [404] * 3
        assert responses[0].json() == responses[1].json() == responses[2].json()
    payload = {"external_reference": "portfolio-001", "name": "Nome"}
    responses = [
        client.post(url(a), {**payload, "creditor_id": str(value)}, format="json")
        for value in (foreign.id, uuid4())
    ]
    assert (
        all(r.status_code == 404 for r in responses) and responses[0].json() == responses[1].json()
    )
    assert not AuditEvent.objects.filter(action="access.denied", target_id=external.id).exists()
    assert (
        client.post(url(a), {**payload, "creditor_id": str(parent.id)}, format="json").status_code
        == 409
    )
    assert AuditEvent.objects.filter(
        action="portfolio.create",
        outcome="DENIED",
        reason_code="DUPLICATE_RESOURCE",
        tenant_id=a.id,
    ).exists()
    assert (
        client.post(url(a), {**payload, "creditor_id": str(other.id)}, format="json").status_code
        == 201
    )
    assert client.get(url(a)).json()["count"] == 2
    assert (
        DjangoPortfolioRepository().get_by_external_reference(
            TenantContext(a.id), parent.id, " PORTFOLIO-001 "
        )
        == row
    )


def test_inactive_parent_rules(world, client_for):
    a, _, users = world
    row = create(a)
    client = client_for(users["ma"])
    Creditor.objects.filter(pk=row.creditor_id).update(status="INACTIVE")
    assert (
        client.post(
            url(a),
            {"creditor_id": str(row.creditor_id), "external_reference": "other", "name": "Nome"},
            format="json",
        ).status_code
        == 409
    )
    assert Portfolio.objects.get(pk=row.id).status == "ACTIVE"
    assert client.get(url(a, row)).status_code == 200
    assert client.patch(url(a, row), {"name": "Outro"}, format="json").status_code == 200
    assert client.patch(url(a, row), {"status": "INACTIVE"}, format="json").status_code == 200
    response = client.patch(url(a, row), {"name": "Proibido", "status": "ACTIVE"}, format="json")
    assert response.status_code == 409
    assert Portfolio.objects.get(pk=row.id).name == "Outro"
    assert AuditEvent.objects.filter(
        action="portfolio.update", outcome="DENIED", reason_code="BUSINESS_RULE_VIOLATION"
    ).exists()
    Creditor.objects.filter(pk=row.creditor_id).update(status="ACTIVE")
    assert Portfolio.objects.get(pk=row.id).status == "INACTIVE"
    assert client.patch(url(a, row), {"status": "ACTIVE"}, format="json").status_code == 200


@pytest.mark.parametrize(
    "query",
    [
        "offset=-1",
        "limit=0",
        "limit=101",
        "limit=no",
        "status=ARCHIVED",
        "creditor_id=bad",
        "unknown=true",
    ],
)
def test_invalid_filters(world, client_for, query):
    a, _, users = world
    assert client_for(users["ma"]).get(url(a) + "?" + query).status_code == 400


def test_pagination_filters_and_sql(world, client_for):
    a, b, users = world
    parent = creditor(a)
    rows = [create(a, parent, reference=f"ref-{i}") for i in range(3)]
    Portfolio.objects.filter(pk=rows[1].id).update(status="INACTIVE")
    create(a)
    foreign = creditor(b)
    client = client_for(users["oa"])
    with CaptureQueriesContext(connection) as queries:
        data = client.get(url(a) + f"?creditor_id={parent.id}&offset=1&limit=1").json()
    assert data["count"] == 3 and data["results"][0]["id"] == str(rows[1].id)
    assert any("LIMIT 1 OFFSET 1" in q["sql"] for q in queries)
    assert client.get(url(a) + f"?creditor_id={parent.id}&status=INACTIVE").json()["count"] == 1
    for value in (foreign.id, uuid4()):
        assert client.get(url(a) + f"?creditor_id={value}").json()["count"] == 0
    assert client.delete(url(a, rows[0])).status_code == 405


@pytest.mark.parametrize("operation", ["create", "update"])
def test_audit_failure_rolls_back(world, client_for, monkeypatch, operation):
    a, _, users = world
    row = create(a)

    def fail(*args, **kwargs):
        raise AuditUnavailableError("unavailable")

    monkeypatch.setattr(
        "modules.debts.infrastructure.repositories.django_portfolio_repository.security_event", fail
    )
    client = client_for(users["ma"])
    response = (
        client.post(
            url(a),
            {"creditor_id": str(row.creditor_id), "external_reference": "new", "name": "Nome"},
            format="json",
        )
        if operation == "create"
        else client.patch(url(a, row), {"name": "Novo"}, format="json")
    )
    assert response.status_code == 503
    assert Portfolio.objects.count() == 1 and Portfolio.objects.get(pk=row.id).name == row.name
    assert AuditEvent.objects.filter(
        action="portfolio." + operation, outcome="FAILURE", reason_code="PERSISTENCE_FAILURE"
    ).exists()


def test_external_rollback_removes_event_and_mutation(world):
    a, _, _ = world
    parent = creditor(a)
    with pytest.raises(RuntimeError), transaction.atomic():
        create(a, parent)
        raise RuntimeError("rollback")
    assert not Portfolio.objects.exists()
    assert not AuditEvent.objects.filter(action="portfolio.create").exists()
    row = create(a, parent)
    with pytest.raises(RuntimeError), transaction.atomic():
        DjangoPortfolioRepository().update(TenantContext(a.id), row.id, "Outro", None)
        raise RuntimeError("rollback")
    assert Portfolio.objects.get(pk=row.id).name == row.name
    assert not AuditEvent.objects.filter(action="portfolio.update").exists()


@pytest.mark.parametrize("method", ["post", "patch"])
def test_unexpected_integrity_is_503_with_portfolio_failure(world, client_for, monkeypatch, method):
    from django.db import IntegrityError

    a, _, users = world
    row = create(a)

    def fail(*args, **kwargs):
        raise IntegrityError("private database diagnostic")

    monkeypatch.setattr(DjangoPortfolioRepository, "create" if method == "post" else "update", fail)
    client = client_for(users["ma"])
    if method == "post":
        response = client.post(
            url(a),
            {"creditor_id": str(row.creditor_id), "external_reference": "new", "name": "Nome"},
            format="json",
        )
    else:
        response = client.patch(url(a, row), {"name": "Novo"}, format="json")
    assert response.status_code == 503
    assert "private database diagnostic" not in str(response.json())
    action = "portfolio.create" if method == "post" else "portfolio.update"
    assert AuditEvent.objects.filter(action=action, outcome="FAILURE").exists()
    assert not AuditEvent.objects.filter(
        action__in=["customer.create", "customer.update", "creditor.update"], outcome="FAILURE"
    ).exists()


def test_read_domain_error_without_mutation_audit_action(world, client_for, monkeypatch):
    from modules.debts.domain.exceptions import InvalidPortfolioError

    a, _, users = world

    def fail(*args, **kwargs):
        raise InvalidPortfolioError("invalid pagination")

    monkeypatch.setattr(DjangoPortfolioRepository, "list_page", fail)
    response = client_for(users["ma"]).get(url(a))
    assert response.status_code == 400
    assert AuditEvent.objects.filter(
        action="access.denied", tenant_id=a.id, reason_code="INVALID_CONTEXT"
    ).exists()
