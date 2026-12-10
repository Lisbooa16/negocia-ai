from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import DatabaseError, transaction

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion, Portfolio
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .balance_helpers import payload, update, url
from .financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db


@pytest.fixture
def financial(world):
    a, b, users = world
    resources = setup(a, users["ma"])
    return a, b, users, create_debt(a, resources[3], resources[2], users["ma"]), resources


def test_versions_replay_history_and_canonicalization(financial, client_for):
    a, _, users, debt, _ = financial
    client = client_for(users["ma"])
    first = client.post(url(a, debt), payload(), format="json")
    assert first.status_code == 201, first.data
    second = client.post(
        url(a, debt),
        payload(
            expected_version=2, external_update_reference="update-002", outstanding_amount="4000"
        ),
        format="json",
    )
    assert second.status_code == 201
    before = Debt.objects.values().get(pk=debt.id)
    replay = client.post(
        url(a, debt),
        payload(outstanding_amount="4500.0", external_update_reference=" UPDATE-001 "),
        format="json",
    )
    assert replay.status_code == 200 and replay.json() == dict(first.json(), replayed=True)
    assert before == Debt.objects.values().get(pk=debt.id)
    events = AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS")
    assert events.count() == 2 and set(events.values_list("target_id", flat=True)) == {debt.id}
    event = events.get(correlation_id=first["X-Correlation-ID"])
    assert event.actor_id == users["ma"].pk and event.target_type == "DEBT"
    assert event.metadata == {"source": "INTERNAL"}
    history = client_for(users["oa"]).get(url(a, debt, True)).json()
    assert [r["version"] for r in history["results"]] == [3, 2, 1]
    initial = history["results"][-1]
    assert (
        initial["previous_status"]
        is initial["previous_outstanding_amount"]
        is initial["reason_code"]
        is None
    )
    assert all("actor_id" not in row and "tenant_id" not in row for row in history["results"])
    assert DebtBalanceVersion.objects.get(debt_id=debt.id, version=1).outstanding_amount == Decimal(
        "5500"
    )
    assert Debt.objects.get(pk=debt.id).original_amount == Decimal("5000")


@pytest.mark.parametrize(
    "status,amount,reason",
    [("SETTLED", "0.00", "SETTLEMENT_CONFIRMED"), ("CANCELLED", None, "INVALID_DEBT")],
)
def test_terminal_replay_and_rejection(financial, client_for, status, amount, reason):
    a, _, users, debt, _ = financial
    data = payload(status=status, reason_code=reason)
    if amount is None:
        data.pop("outstanding_amount")
    else:
        data["outstanding_amount"] = amount
    client = client_for(users["ma"])
    first = client.post(url(a, debt), data, format="json")
    assert first.status_code == 201, first.data
    assert first.json()["snapshot"]["outstanding_amount"] == (amount or "5500.00")
    assert client.post(url(a, debt), data, format="json").status_code == 200
    response = client.post(
        url(a, debt), payload(expected_version=2, external_update_reference="other"), format="json"
    )
    assert response.status_code == 409 and response.json()["code"] == "invalid_transition"
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 2


@pytest.mark.parametrize(
    "change,code",
    [
        (dict(outstanding_amount="5500"), "no_change"),
        (dict(expected_version=2), "version_conflict"),
    ],
)
def test_rejected_key_is_reusable(financial, client_for, change, code):
    a, _, users, debt, _ = financial
    client = client_for(users["ma"])
    before = Debt.objects.values().get(pk=debt.id)
    response = client.post(url(a, debt), payload(**change), format="json")
    assert response.status_code == 409 and response.json()["code"] == code
    assert before == Debt.objects.values().get(pk=debt.id)
    assert not AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS").exists()
    assert client.post(url(a, debt), payload(), format="json").status_code == 201


@pytest.mark.parametrize(
    "change",
    [
        dict(expected_version=2),
        dict(status="SETTLED", outstanding_amount="0", reason_code="SETTLEMENT_CONFIRMED"),
        dict(outstanding_amount="4400"),
        dict(source="MANUAL"),
        dict(reason_code="BALANCE_CORRECTION"),
    ],
)
def test_idempotency_conflict(financial, client_for, change):
    a, _, users, debt, _ = financial
    client = client_for(users["ma"])
    assert client.post(url(a, debt), payload(), format="json").status_code == 201
    before = Debt.objects.values().get(pk=debt.id)
    response = client.post(url(a, debt), payload(**change), format="json")
    assert response.status_code == 409 and response.json()["code"] == "idempotency_conflict"
    assert before == Debt.objects.values().get(pk=debt.id)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_version", True),
        ("expected_version", "1"),
        ("expected_version", 1.0),
        ("expected_version", 0),
        ("expected_version", 2**63),
        ("outstanding_amount", 1),
        ("outstanding_amount", 1.0),
        ("outstanding_amount", True),
        ("outstanding_amount", None),
        ("outstanding_amount", "1e3"),
        ("outstanding_amount", "NaN"),
        ("outstanding_amount", "Infinity"),
        ("outstanding_amount", "1.001"),
        ("outstanding_amount", "0"),
        ("outstanding_amount", "10000000000000000"),
        ("source", "INITIAL_REGISTRATION"),
        ("reason_code", "INVALID_DEBT"),
        ("currency", "BRL"),
        ("tenant_id", str(uuid4())),
        ("actor_id", 42),
        ("version", 2),
        ("debt_id", str(uuid4())),
        ("creditor_id", str(uuid4())),
        ("contract_id", str(uuid4())),
        ("portfolio_id", str(uuid4())),
        ("occurred_at", "2026-01-01"),
        ("unknown", "x"),
    ],
)
def test_strict_payload(financial, client_for, field, value):
    a, _, users, debt, _ = financial
    before = Debt.objects.values().get(pk=debt.id)
    response = client_for(users["ma"]).post(url(a, debt), payload(**{field: value}), format="json")
    assert response.status_code == 400, response.data
    assert before == Debt.objects.values().get(pk=debt.id)
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 1


@pytest.mark.parametrize("amount", [None, "5500", "0"])
def test_cancellation_rejects_explicit_amount(financial, client_for, amount):
    a, _, users, debt, _ = financial
    response = client_for(users["ma"]).post(
        url(a, debt),
        payload(status="CANCELLED", outstanding_amount=amount, reason_code="INVALID_DEBT"),
        format="json",
    )
    assert response.status_code == 400


@pytest.mark.parametrize("label", [None, "super", "external", "inactive", "disabled", "mb", "oa"])
def test_rbac(financial, client_for, label):
    a, _, users, debt, _ = financial
    client = client_for(users[label] if label else None)
    assert client.post(url(a, debt), payload(), format="json").status_code == 403
    assert client.get(url(a, debt, True)).status_code == (200 if label == "oa" else 403)
    assert Debt.objects.get(pk=debt.id).balance_version == 1


@pytest.mark.parametrize("state", ["csrf", "suspension", "revocation", "demotion"])
def test_security_state(financial, client_for, state):
    a, _, users, debt, _ = financial
    client = client_for(users["ma"], csrf=state != "csrf")
    if state == "suspension":
        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    elif state in {"revocation", "demotion"}:
        Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(
            **({"status": "INACTIVE"} if state == "revocation" else {"role": "OPERATOR"})
        )
    assert client.post(url(a, debt), payload(), format="json").status_code == 403
    assert Debt.objects.get(pk=debt.id).balance_version == 1


def test_inactive_parents_and_key_scope(financial, client_for):
    a, _, users, debt, resources = financial
    second = create_debt(a, resources[3], resources[2], users["ma"], "second")
    Creditor.objects.filter(pk=resources[0].id).update(status="INACTIVE")
    Portfolio.objects.filter(pk=resources[2].id).update(status="INACTIVE")
    client = client_for(users["ma"])
    for resource in (debt, second):
        assert client.post(url(a, resource), payload(), format="json").status_code == 201
        assert client.get(url(a, resource, True)).status_code == 200
    assert (
        Creditor.objects.get(pk=resources[0].id).status
        == Portfolio.objects.get(pk=resources[2].id).status
        == "INACTIVE"
    )


def test_other_authorized_manager_replays_original_actor(financial, client_for):
    a, _, users, debt, _ = financial
    update(a, users["ma"], debt)
    Membership.objects.create(tenant_id=a.id, user=users["mb"], role="MANAGER", status="ACTIVE")
    response = client_for(users["mb"]).post(url(a, debt), payload(), format="json")
    assert response.status_code == 200
    assert DebtBalanceVersion.objects.get(debt_id=debt.id, version=2).actor_id == users["ma"].pk


def test_idor_missing_and_cache(financial, client_for):
    a, b, users, _, _ = financial
    resources = setup(b)
    external = create_debt(b, resources[3], resources[2])
    client = client_for(users["ma"])
    for history in (False, True):
        method = client.get if history else lambda path: client.post(path, payload(), format="json")
        missing = method(url(a, SimpleNamespace(id=uuid4()), history))
        foreign = method(url(a, external, history))
        assert missing.status_code == foreign.status_code == 404
        assert missing.json() == foreign.json()
        assert "no-store" in foreign["Cache-Control"] and "private" in foreign["Cache-Control"]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "unknown=x", "limit=1.5"])
def test_invalid_history_query(financial, client_for, query):
    a, _, users, debt, _ = financial
    assert client_for(users["ma"]).get(url(a, debt, True) + "?" + query).status_code == 400


def test_history_sql_pagination(financial, client_for):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    a, _, users, debt, _ = financial
    update(a, users["ma"], debt)
    client = client_for(users["oa"])
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url(a, debt, True) + "?limit=1&offset=1")
    assert response.status_code == 200 and response.json()["count"] == 2
    assert [r["version"] for r in response.json()["results"]] == [1]
    assert any(
        'ORDER BY "debts_debtbalanceversion"."version" DESC LIMIT 1 OFFSET 1' in q["sql"]
        for q in captured
    )
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize("corruption", ["missing", "amount", "version", "status"])
def test_projection_unavailable(financial, client_for, corruption, caplog):
    a, _, users, debt, _ = financial
    if corruption == "missing":
        DebtBalanceVersion.objects.filter(debt_id=debt.id).delete()
    else:
        Debt.objects.filter(pk=debt.id).update(
            **{
                "amount": {"outstanding_amount": Decimal("5400")},
                "version": {"balance_version": 2},
                "status": {"status": "CANCELLED"},
            }[corruption]
        )
    before = Debt.objects.values().get(pk=debt.id)
    response = client_for(users["ma"]).post(
        url(a, debt), payload(expected_version=before["balance_version"]), format="json"
    )
    assert response.status_code == 503 and response.json()["code"] == "financial_state_unavailable"
    assert before == Debt.objects.values().get(pk=debt.id)
    assert "financial_state_unavailable" in caplog.text and "5400" not in caplog.text


@pytest.mark.parametrize("stage", ["snapshot", "projection", "audit", "outer"])
def test_atomic_rollback_and_key_reuse(financial, stage):
    a, _, users, debt, _ = financial
    before = Debt.objects.values().get(pk=debt.id)
    targets = {
        "snapshot": (
            "modules.debts.infrastructure.django.models.DebtBalanceVersion.objects.create",
            DatabaseError(),
        ),
        "projection": ("django.db.models.query.QuerySet.update", DatabaseError()),
        "audit": (
            "modules.audit.infrastructure.repositories.events.DjangoAuditWriter.append",
            AuditUnavailableError(),
        ),
    }
    if stage == "outer":
        with pytest.raises(RuntimeError), transaction.atomic():
            update(a, users["ma"], debt)
            raise RuntimeError("rollback")
    else:
        target, failure = targets[stage]
        with patch(target, side_effect=failure), pytest.raises(type(failure)):
            update(a, users["ma"], debt)
    assert before == Debt.objects.values().get(pk=debt.id)
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 1
    assert not AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS").exists()
    assert not update(a, users["ma"], debt).replayed


def test_earlier_replay_after_settlement(financial, client_for):
    a, _, users, debt, _ = financial
    original = update(a, users["ma"], debt).snapshot
    update(
        a,
        users["ma"],
        debt,
        expected_version=2,
        external_update_reference="settlement",
        status="SETTLED",
        outstanding_amount="0",
        reason_code="SETTLEMENT_CONFIRMED",
    )
    before = Debt.objects.values().get(pk=debt.id)
    response = client_for(users["ma"]).post(url(a, debt), payload(), format="json")
    assert response.status_code == 200 and response.json()["snapshot"]["id"] == str(original.id)
    assert before == Debt.objects.values().get(pk=debt.id)
    assert before["balance_version"] == 3 and before["status"] == "SETTLED"


@pytest.mark.parametrize(
    "failure,code",
    [
        (DatabaseError("sensitive driver details"), "persistence_unavailable"),
        (AuditUnavailableError("sensitive driver details"), "audit_unavailable"),
    ],
)
def test_http_storage_errors_are_sanitized(financial, client_for, failure, code):
    a, _, users, debt, _ = financial
    before = Debt.objects.values().get(pk=debt.id)
    client = client_for(users["ma"])
    with patch(
        "modules.debts.infrastructure.repositories.django_balance_repository.security_event",
        side_effect=failure,
    ):
        response = client.post(url(a, debt), payload(), format="json")
    assert response.status_code == 503 and response.json()["code"] == code
    assert "sensitive" not in str(response.content)
    assert before == Debt.objects.values().get(pk=debt.id)
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 1
    events = AuditEvent.objects.filter(action="debt.balance.update")
    assert not events.filter(outcome="SUCCESS").exists()
    assert events.get().outcome == "FAILURE"
