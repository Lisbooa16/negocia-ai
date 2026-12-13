import json
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from modules.debts.domain.balance_update import BalanceUpdateCommand
from modules.debts.domain.balance_version import BalanceReason, BalanceSource
from modules.debts.domain.debt import DebtStatus
from modules.debts.infrastructure.repositories.django_balance_repository import (
    DjangoBalanceRepository,
)
from modules.identity.infrastructure.django.models import Membership
from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.tenancy.application.tenant_context import TenantContext
from tests.integration.consumer_access.conftest import debt, login
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy

pytestmark = pytest.mark.django_db(transaction=True)


def test_all_consumer_routes_with_explicit_test_agreement_port(
    world, consumer_client, settings, monkeypatch
):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-http-idempotency-key-0001"
    agreements = TestAgreementLookup()
    monkeypatch.setattr(
        "modules.negotiation.infrastructure.eligibility.DjangoEligibilityRepository",
        lambda: DjangoEligibilityRepository(agreements),
    )
    monkeypatch.setattr(
        "modules.negotiation.infrastructure.offers.DjangoOfferRepository",
        lambda: DjangoOfferRepository(agreements),
    )
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    login(consumer_client, tenant, customer)

    def post(url, body):
        result = consumer_client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        assert result.status_code == 200, result.content
        assert "no-store" in result["Cache-Control"]
        return result.json()

    opened = post(f"/api/v1/consumer/debts/{row.id}/negotiations/", {})
    base = f"/api/v1/consumer/negotiations/{opened['id']}/"
    assert consumer_client.get(base).json()["id"] == opened["id"]
    assert post(base + "eligibility/", {"expected_session_version": 1})["reason"] == "ELIGIBLE"
    initial = post(base + "offers/initial/", {"expected_session_version": 2})
    assert consumer_client.get(base + "offers/current/").json()["id"] == initial["id"]
    counter = post(
        base + "offers/counter/",
        {
            "expected_session_version": initial["session_version"],
            "expected_offer_revision": initial["id"],
            "monthly_budget": "60",
            "down_payment_budget": "0",
        },
    )
    staff = get_user_model().objects.create_user(username=uuid4().hex)
    Membership.objects.create(tenant=tenant, user=staff, role="MANAGER")
    DjangoBalanceRepository().apply_update(
        TenantContext(tenant.id, staff.pk),
        row.id,
        BalanceUpdateCommand(
            1,
            uuid4().hex,
            DebtStatus.OPEN,
            Decimal("100"),
            BalanceSource.MANUAL,
            BalanceReason.BALANCE_CORRECTION,
        ),
    )
    assert consumer_client.get(base + "offers/current/").json()["status"] == "STALE"
    refreshed = post(
        base + "offers/refresh/",
        {
            "expected_session_version": counter["session_version"],
            "expected_offer_revision": counter["id"],
        },
    )
    assert refreshed["id"] != counter["id"]
    assert post(base + "handoff/", {"expected_session_version": refreshed["session_version"]})[
        "requested"
    ]
    assert (
        post(base + "close/", {"expected_session_version": refreshed["session_version"]})["status"]
        == "CLOSED"
    )
    history = consumer_client.get(base + "history/?limit=2").json()
    assert len(history["results"]) == 2 and history["next_after"] == 2
    assert consumer_client.get(base + "history/?after=2&limit=100").json()["results"][0]["seq"] == 3


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "eligibility/",
        "offers/initial/",
        "offers/counter/",
        "offers/current/",
        "offers/refresh/",
        "close/",
        "handoff/",
        "history/",
    ],
)
def test_queries_and_external_resources_rejected(world, consumer_client, suffix):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    opened = consumer_client.post(
        f"/api/v1/consumer/debts/{row.id}/negotiations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    ).json()
    url = f"/api/v1/consumer/negotiations/{opened['id']}/{suffix}?tenant_id={tenant.id}"
    if suffix in ("", "offers/current/", "history/"):
        result = consumer_client.get(url)
    else:
        result = consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert result.status_code == 400


@pytest.mark.parametrize("payload", [[], None, "unexpected"])
def test_json_root_must_be_object(world, consumer_client, payload):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    response = consumer_client.generic(
        "POST",
        f"/api/v1/consumer/debts/{row.id}/negotiations/",
        json.dumps(payload),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )
    assert response.status_code == 400


def test_staff_http_history_rbac_cursor_and_fail_closed_quota(world, consumer_client, settings):
    tenant, other, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    opened = consumer_client.post(
        f"/api/v1/consumer/debts/{row.id}/negotiations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    ).json()
    user = get_user_model().objects.create_user(username=uuid4().hex, is_superuser=True)
    client = APIClient()
    client.force_login(user)
    url = f"/api/v1/tenants/{tenant.id}/negotiations/{opened['id']}/history/"
    assert client.get(url).status_code == 403
    Membership.objects.create(tenant=tenant, user=user, role="OPERATOR")
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()["results"][0]["actor_kind"] == "CONSUMER"
    assert "no-store" in response["Cache-Control"]
    assert client.get(url + "?limit=0").status_code == 400
    assert client.get(url + "?limit=1&limit=2").status_code == 400
    assert client.get(url.replace(str(tenant.id), str(other.id))).status_code == 403
    assert client.get(url.replace(opened["id"], str(uuid4()))).status_code == 404
