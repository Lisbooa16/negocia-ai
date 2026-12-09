from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Contract, Debt, DebtBalanceVersion
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .financial_helpers import create_debt, payload, setup, url

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["contract", "debt"])
def test_manager_create_read_operator_read(world, client_for, kind):
    a, _, users = world
    resources = setup(a, users["ma"])
    manager = client_for(users["ma"])
    response = manager.post(url(a, kind), payload(kind, *resources), format="json")
    assert response.status_code == 201, response.data
    data = response.json()
    assert "tenant_id" not in data and "cpf" not in str(data)
    assert data["creditor_id"] == str(resources[0].id)
    operator = client_for(users["oa"])
    assert operator.get(url(a, kind) + data["id"] + "/").json() == data
    assert operator.get(url(a, kind)).status_code == 200
    assert operator.post(url(a, kind), payload(kind, *resources), format="json").status_code == 403
    event = AuditEvent.objects.get(action=kind + ".create", target_id=data["id"])
    assert str(event.correlation_id) == response["X-Correlation-ID"]
    assert event.actor_id == users["ma"].pk and event.target_type == kind.upper()
    assert event.metadata == {"source": "INTERNAL"}
    if kind == "debt":
        snapshot = DebtBalanceVersion.objects.get(debt_id=data["id"])
        assert (
            snapshot.outstanding_amount,
            snapshot.status,
            snapshot.currency,
            snapshot.version,
        ) == (Decimal("5500"), "OPEN", "BRL", 1)
        assert data["outstanding_amount"] == "5500.00"


@pytest.mark.parametrize("kind", ["contract", "debt"])
@pytest.mark.parametrize("label", [None, "super", "external", "inactive", "disabled", "mb"])
def test_no_bypass(world, client_for, kind, label):
    a, _, users = world
    client = client_for(users[label] if label else None)
    assert client.get(url(a, kind)).status_code == 403
    assert client.post(url(a, kind), {}, format="json").status_code == 403


@pytest.mark.parametrize("kind", ["contract", "debt"])
@pytest.mark.parametrize("state", ["csrf", "tenant", "membership"])
def test_mutation_authorization(world, client_for, kind, state):
    a, _, users = world
    resources = setup(a)
    client = client_for(users["ma"], csrf=state != "csrf")
    if state == "tenant":
        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    if state == "membership":
        Membership.objects.filter(user=users["ma"]).update(status="INACTIVE")
    before = Contract.objects.count(), Debt.objects.count(), DebtBalanceVersion.objects.count()
    response = client.post(url(a, kind), payload(kind, *resources), format="json")
    assert response.status_code == 403
    assert before == (
        Contract.objects.count(),
        Debt.objects.count(),
        DebtBalanceVersion.objects.count(),
    )
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize("kind", ["contract", "debt"])
def test_foreign_missing_and_no_mutation_endpoints(world, client_for, kind):
    a, b, users = world
    resources = setup(b)
    row = resources[3] if kind == "contract" else create_debt(b, resources[3], resources[2])
    client = client_for(users["ma"])
    missing = client.get(url(a, kind) + str(uuid4()) + "/")
    foreign = client.get(url(a, kind, row))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    assert client.patch(url(a, kind, row), {}, format="json").status_code == 405
    assert client.delete(url(a, kind, row)).status_code == 405
    assert "no-store" in foreign["Cache-Control"]


@pytest.mark.parametrize("kind", ["contract", "debt"])
@pytest.mark.parametrize(
    "field",
    [
        "id",
        "tenant_id",
        "created_at",
        "updated_at",
        "unknown",
        "customer_id",
        "creditor_id",
        "status",
        "balance_version",
    ],
)
def test_forbidden_fields(world, client_for, kind, field):
    if kind == "contract" and field in ("customer_id", "creditor_id"):
        return
    a, _, users = world
    resources = setup(a)
    data = payload(kind, *resources)
    data[field] = "forbidden"
    before = Contract.objects.count(), Debt.objects.count()
    response = client_for(users["ma"]).post(url(a, kind), data, format="json")
    assert response.status_code == 400
    assert "forbidden" not in str(response.data)
    assert before == (Contract.objects.count(), Debt.objects.count())


@pytest.mark.parametrize(
    "value",
    [
        0,
        1,
        True,
        1.2,
        "0.00",
        "-1.00",
        "NaN",
        "sNaN",
        "Infinity",
        "-Infinity",
        "100.001",
        "1.000",
        "1e3",
        "1E+3",
        "1.000,50",
        "10000000000000000",
        " 1.00",
        "1.00\n",
        None,
    ],
)
@pytest.mark.parametrize("field", ["original_amount", "outstanding_amount"])
def test_rejected_money(world, client_for, field, value):
    a, _, users = world
    data = payload("debt", *setup(a))
    data[field] = value
    response = client_for(users["ma"]).post(url(a, "debt"), data, format="json")
    assert response.status_code == 400, response.data
    assert not Debt.objects.exists() and not DebtBalanceVersion.objects.exists()


@pytest.mark.parametrize("amount", ["0.01", "9999999999999999.99"])
def test_exact_roundtrip(world, client_for, amount):
    a, _, users = world
    data = payload("debt", *setup(a))
    data.update(original_amount=amount, outstanding_amount=amount)
    client = client_for(users["ma"])
    response = client.post(url(a, "debt"), data, format="json")
    assert response.status_code == 201, response.data
    assert response.data["original_amount"] == response.data["outstanding_amount"] == amount
    assert client.get(url(a, "debt") + response.data["id"] + "/").data == response.data
    assert Debt.objects.get().original_amount == Decimal(amount)


@pytest.mark.parametrize(
    "field,value",
    [
        ("currency", "USD"),
        ("due_date", "2026-02-30"),
        ("due_date", "2026-01-01T00:00:00Z"),
        ("due_date", "2026-1-1"),
    ],
)
def test_invalid_date_currency(world, client_for, field, value):
    a, _, users = world
    data = payload("debt", *setup(a))
    data[field] = value
    assert client_for(users["ma"]).post(url(a, "debt"), data, format="json").status_code == 400
    assert not Debt.objects.exists()


@pytest.mark.parametrize("kind", ["contract", "debt"])
def test_duplicate_audited_and_sanitized(world, client_for, kind, caplog):
    a, _, users = world
    data = payload(kind, *setup(a))
    client = client_for(users["ma"])
    assert client.post(url(a, kind), data, format="json").status_code == 201
    assert client.post(url(a, kind), data, format="json").status_code == 409
    events = AuditEvent.objects.filter(action=kind + ".create")
    assert (
        events.filter(outcome="DENIED", reason_code="DUPLICATE_RESOURCE", target_id=None).count()
        == 1
    )
    assert data["external_reference"] not in caplog.text
    assert "5500" not in caplog.text


@pytest.mark.parametrize("kind", ["contract", "debt"])
@pytest.mark.parametrize("failure", ["audit", "unexpected", "outer"])
def test_atomic_failure(world, client_for, kind, failure):
    a, _, users = world
    data = payload(kind, *setup(a))
    before = (
        Contract.objects.count(),
        Debt.objects.count(),
        DebtBalanceVersion.objects.count(),
        AuditEvent.objects.filter(outcome="SUCCESS").count(),
    )
    client = client_for(users["ma"])
    if failure == "outer":
        with transaction.atomic():
            assert client.post(url(a, kind), data, format="json").status_code == 201
            transaction.set_rollback(True)
    else:
        target = (
            "modules.audit.infrastructure.repositories.events.DjangoAuditWriter.append"
            if failure == "audit"
            else "modules.debts.infrastructure.django.models." + kind.title() + ".objects.create"
        )
        with patch(
            target,
            side_effect=AuditUnavailableError()
            if failure == "audit"
            else IntegrityError("private SQL"),
        ):
            response = client.post(url(a, kind), data, format="json")
        assert response.status_code == 503 and "private SQL" not in str(response.data)
    assert before == (
        Contract.objects.count(),
        Debt.objects.count(),
        DebtBalanceVersion.objects.count(),
        AuditEvent.objects.filter(outcome="SUCCESS").count(),
    )


def test_snapshot_failure_rolls_back(world, client_for):
    a, _, users = world
    data = payload("debt", *setup(a))
    with patch.object(
        DebtBalanceVersion.objects, "create", side_effect=IntegrityError("snapshot failed")
    ):
        assert client_for(users["ma"]).post(url(a, "debt"), data, format="json").status_code == 503
    assert not Debt.objects.exists() and not DebtBalanceVersion.objects.exists()
    assert not AuditEvent.objects.filter(action="debt.create", outcome="SUCCESS").exists()


@pytest.mark.parametrize("kind", ["contract", "debt"])
def test_inactive_creditor(world, client_for, kind):
    a, _, users = world
    resources = setup(a)
    Creditor.objects.filter(pk=resources[0].id).update(status="INACTIVE")
    assert (
        client_for(users["ma"])
        .post(url(a, kind), payload(kind, *resources), format="json")
        .status_code
        == 409
    )


def test_scoped_relationships_and_filters(world, client_for):
    a, b, users = world
    own = setup(a)
    foreign = setup(b)
    client = client_for(users["ma"])
    data = payload("debt", *own)
    for field, external in [("contract_id", foreign[3].id), ("portfolio_id", foreign[2].id)]:
        bad = {**data, field: str(external)}
        response = client.post(url(a, "debt"), bad, format="json")
        bad[field] = str(uuid4())
        missing = client.post(url(a, "debt"), bad, format="json")
        assert response.status_code == missing.status_code == 404 and response.data == missing.data
    from .portfolio_helpers import create, creditor

    other = create(a, creditor(a))
    assert (
        client.post(
            url(a, "debt"), {**data, "portfolio_id": str(other.id)}, format="json"
        ).status_code
        == 409
    )
    assert not Debt.objects.exists()
    assert client.post(url(a, "debt"), data, format="json").status_code == 201
    for field, expected in [
        ("creditor_id", own[0].id),
        ("customer_id", own[1].id),
        ("portfolio_id", own[2].id),
        ("contract_id", own[3].id),
        ("status", "OPEN"),
        ("due_date_from", "2026-08-10"),
        ("due_date_to", "2026-08-10"),
    ]:
        assert client.get(url(a, "debt"), {field: str(expected)}).data["count"] == 1
    assert client.get(url(a, "debt"), {"customer_id": str(foreign[1].id)}).data["count"] == 0
    assert client.get(url(a, "debt"), {"offset": 1, "limit": 1}).data["results"] == []
    for query in [
        {"unknown": "x"},
        {"limit": 101},
        {"offset": -1},
        {"creditor_id": "bad"},
        {"due_date_from": "2027-01-01", "due_date_to": "2026-01-01"},
    ]:
        assert client.get(url(a, "debt"), query).status_code == 400
    Creditor.objects.filter(pk=own[0].id).update(status="INACTIVE")
    assert client.get(url(a, "debt")).data["count"] == 1


def test_inactive_portfolio_and_historical_read(world, client_for):
    from modules.debts.infrastructure.django.models import Portfolio

    a, _, users = world
    resources = setup(a)
    row = create_debt(a, resources[3], resources[2])
    Portfolio.objects.filter(pk=resources[2].id).update(status="INACTIVE")
    client = client_for(users["ma"])
    assert (
        client.post(url(a, "debt"), payload("debt", *resources), format="json").status_code == 409
    )
    assert client.get(url(a, "debt", row)).status_code == 200
    assert Debt.objects.count() == DebtBalanceVersion.objects.count() == 1


def test_contract_without_cpf_key_and_external_customer(world, client_for, settings):
    a, b, users = world
    resources = setup(a)
    foreign = setup(b)
    client = client_for(users["ma"])
    settings.CUSTOMER_CPF_HMAC_KEY = ""
    data = payload("contract", *resources)
    assert client.post(url(a, "contract"), data, format="json").status_code == 201
    data["customer_id"] = str(foreign[1].id)
    response = client.post(url(a, "contract"), data, format="json")
    data["customer_id"] = str(uuid4())
    missing = client.post(url(a, "contract"), data, format="json")
    assert response.status_code == missing.status_code == 404 and response.data == missing.data
