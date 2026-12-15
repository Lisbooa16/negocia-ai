from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from modules.identity.infrastructure.django.models import Membership, User
from modules.payments.infrastructure.django.models import PaymentCharge
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from modules.reporting.views import RecoveryQuery
from tests.integration.consumer_access.conftest import login
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


def staff(tenant, role="MANAGER"):
    user = User.objects.create_user(uuid4().hex, password="synthetic-only")
    Membership.objects.create(user=user, tenant_id=tenant.id, role=role)
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    return client


def path(tenant):
    today = timezone.localdate().isoformat()
    return f"/api/v1/tenants/{tenant.id}/dashboard/recovery/?date_from={today}&date_to={today}"


def test_real_financial_facts_and_duplicate_webhook(world):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL financial invariants required")
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    event = event_for(charge, config)
    eid = inbox.receive(event)
    assert inbox.receive(event) == eid
    assert inbox.process(eid) == "DONE"
    client = staff(world[0])
    response = client.get(path(world[0]))
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["metrics"]["agreements_created"] == 1
    assert result["metrics"]["agreed_amount"] == format(charge.amount, ".2f")
    assert result["metrics"]["gross_received_amount"] == format(charge.amount, ".2f")
    assert result["metrics"]["gross_allocated_amount"] == format(charge.amount, ".2f")
    assert result["metrics"]["agreements_settled_in_period"] == 1
    assert "no-store" in response["Cache-Control"]
    assert result["availability"]["net_recovery"].startswith("unavailable")
    foreign = client.get(path(world[1]))
    assert foreign.status_code == 403


def test_roles_empty_and_foreign_filter(world):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL read snapshot required")
    assert staff(world[0], "OPERATOR").get(path(world[0])).status_code == 403
    client = staff(world[0])
    result = client.get(path(world[0]) + f"&portfolio_id={uuid4()}")
    assert result.status_code == 200
    assert result.json()["metrics"]["gross_received_amount"] == "0.00"
    assert result.json()["series"] == []
    assert client.get(path(world[0]) + "&date_from=2026-01-01").status_code == 400


@pytest.mark.parametrize(
    "start,end,valid",
    [
        ("2024-02-29", "2024-03-01", True),
        ("2025-02-29", "2025-03-01", False),
        ("2026-12-31", "2026-12-01", False),
        ("2020-01-01", "2026-12-01", False),
    ],
)
def test_period_validation(start, end, valid):
    query = RecoveryQuery(data={"date_from": start, "date_to": end})
    assert query.is_valid() is valid


def test_context_capabilities_and_revocation(world):
    client = staff(world[0])
    result = client.get("/api/v1/auth/context/")
    assert result.status_code == 200
    memberships = result.json()["memberships"]
    assert len(memberships) == 1 and "dashboard:read" in memberships[0]["permissions"]
    Membership.objects.filter(tenant_id=world[0].id).update(status="INACTIVE")
    assert client.get("/api/v1/auth/context/").json()["memberships"] == []


def test_equal_distinct_payments_and_currencies_are_not_collapsed(world):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL financial invariants required")
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    event = event_for(charge, config)
    inbox.process(inbox.receive(event))
    inbox.process(inbox.receive(replace(event, external_event_id=str(uuid4()))))
    inbox.process(inbox.receive(event_for(charge, config)))
    inbox.process(inbox.receive(replace(event_for(charge, config), currency="USD")))
    result = staff(world[0]).get(path(world[0])).json()
    assert result["metrics"]["gross_received_amount"] == format(charge.amount * Decimal(2), ".2f")
    assert result["metrics"]["gross_allocated_amount"] == format(charge.amount, ".2f")
    assert {row["currency"] for row in result["received_by_currency"]} == {"BRL", "USD"}
    assert sum(row["affected_transactions"] for row in result["divergences"]) >= 2


def test_consumer_session_and_agreement_listing_are_owned(world, consumer_client):
    _, _, aid, *_ = arrange(world)
    login(consumer_client, world[0], world[2])
    session = consumer_client.get("/api/v1/consumer/auth/session/")
    assert session.status_code == 200
    assert set(session.json()) == {"authenticated", "identity_scope"}
    assert consumer_client.get("/api/v1/consumer/auth/session/?tenant_id=other").status_code == 400
    assert consumer_client.get("/api/v1/consumer/agreements/?limit=1&limit=2").status_code == 400
    listing = consumer_client.get("/api/v1/consumer/agreements/")
    assert listing.status_code == 200 and listing.json()["count"] == 1
    assert listing.json()["results"][0]["id"] == str(aid)
    assert (
        consumer_client.get(f"/api/v1/consumer/agreements/?session_id={uuid4()}").json()["count"]
        == 0
    )
    assert consumer_client.get("/api/v1/consumer/agreements/?tenant_id=invalid").status_code == 400
    login(consumer_client, world[0], world[3])
    assert consumer_client.get("/api/v1/consumer/agreements/").json()["count"] == 0
    assert consumer_client.get(f"/api/v1/consumer/agreements/{aid}/").status_code == 404


def test_current_charge_reference_recovers_unknown_and_is_scoped(world, consumer_client):
    _, actor, aid, installment, _, _, charges = arrange(world, gateway_mode="timeout_after")
    charges.create(actor, aid, installment.id, uuid4())
    login(consumer_client, world[0], world[2])
    url = f"/api/v1/consumer/agreements/{aid}/charges/current/"
    response = consumer_client.get(url)
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": str(PaymentCharge.objects.get().id),
            "installment_id": str(installment.id),
            "status": "UNKNOWN",
        }
    ]
    assert consumer_client.get(url + "?tenant_id=other").status_code == 400
    login(consumer_client, world[0], world[3])
    assert consumer_client.get(url).status_code == 404


def test_received_and_allocated_use_different_temporal_cohorts(world, monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL financial invariants required")
    with monkeypatch.context() as frozen:
        frozen.setattr(timezone, "now", lambda: datetime(2026, 11, 15, 12, tzinfo=UTC))
        _, actor, aid, installment, config, _, charges = arrange(world)
        charges.create(actor, aid, installment.id, uuid4())
        charge = PaymentCharge.objects.get()
        event = event_for(charge, config)
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event))
    client = staff(world[0])
    result = client.get(
        f"/api/v1/tenants/{world[0].id}/dashboard/recovery/?date_from=2026-12-01&date_to=2026-12-31"
    )
    assert result.status_code == 200, result.content
    metrics = result.json()["metrics"]
    assert metrics["agreed_amount"] == metrics["gross_received_amount"] == "0.00"
    assert metrics["gross_allocated_amount"] == format(charge.amount, ".2f")


def test_reporting_quota_is_real_and_returns_retry_after(world):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL report required")
    client = staff(world[0])
    for _ in range(30):
        assert client.get(path(world[0])).status_code == 200
    limited = client.get(path(world[0]))
    assert limited.status_code == 429 and int(limited["Retry-After"]) > 0
    assert "metrics" not in limited.json()


def test_reporting_redis_outage_does_not_turn_into_zero(world, settings):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL report required")
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/0"
    response = staff(world[0]).get(path(world[0]))
    assert response.status_code == 503
    assert "metrics" not in response.json()


def test_mandatory_reporting_audit_failure_releases_no_metrics(world, monkeypatch):
    from modules.audit.domain.exceptions import AuditUnavailableError

    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL report required")

    def fail(*args, **kwargs):
        raise AuditUnavailableError()

    monkeypatch.setattr("modules.reporting.views.record", fail)
    response = staff(world[0]).get(path(world[0]))
    assert response.status_code == 503 and "metrics" not in response.json()


def test_uncorrelated_fact_is_visible_only_in_tenant_population(world):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL financial invariants required")
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    unmatched = replace(
        event_for(charge, config), external_reference=uuid4().hex, external_charge_id=uuid4().hex
    )
    inbox.process(inbox.receive(unmatched))
    client = staff(world[0])
    result = client.get(path(world[0])).json()
    assert result["pending_correlation"] == {"decisions": 1, "affected_transactions": 1}
    assert result["metrics"]["gross_received_amount"] == format(charge.amount, ".2f")
    assert result["metrics"]["gross_allocated_amount"] == "0.00"
    scoped = client.get(path(world[0]) + f"&creditor_id={charge.creditor_id}").json()
    assert scoped["pending_correlation"] is None
    assert scoped["metrics"]["gross_received_amount"] == "0.00"


def test_openapi_keeps_consumer_identity_and_financial_report_contracts_distinct():
    response = APIClient().get("/api/v1/schema/?format=json")
    assert response.status_code == 200
    schemas = response.json()["components"]["schemas"]
    assert set(schemas["RecoveryPeriod"]["properties"]) == {"from", "to", "timezone"}
    assert "identity_scope" in schemas["ConsumerSessionResponse"]["properties"]
    assert "debt_id" in schemas["SessionResponse"]["properties"]
    assert "pending_correlation" in schemas["RecoveryResponse"]["properties"]
