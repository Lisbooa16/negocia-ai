from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from modules.consumer_access.application.use_cases.access import IssueGrant
from modules.consumer_access.domain.entities import ConsumerVerification
from modules.consumer_access.infrastructure.security.credentials import generate_grant
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    Debt,
    DebtBalanceVersion,
    Portfolio,
)
from modules.tenancy.infrastructure.django.models import Creditor, Tenant


class SyntheticVerifier:
    """Test-only trusted evidence. Never imported by runtime code."""

    def __init__(self, tenant, customer):
        self.tenant, self.customer = tenant, customer

    def verify(self, evidence):
        assert evidence == "synthetic-authenticated-evidence"
        now = timezone.now()
        return ConsumerVerification(
            uuid4(),
            self.tenant.id,
            self.customer.id,
            "test-provider",
            uuid4().hex,
            now - timedelta(seconds=1),
            now + timedelta(hours=1),
        )


class SyntheticDelivery:
    def deliver(self, verification, credential):
        self.credential = credential


class SyntheticAuthority:
    def authorize(self, tenant_id, resource_id, kind):
        pass


def issue(tenant, customer, delivery=None):
    delivery = delivery or SyntheticDelivery()
    store = DjangoConsumerAccessStore(SyntheticAuthority())
    grant_id = IssueGrant(
        SyntheticVerifier(tenant, customer), delivery, store, generate_grant
    ).execute("synthetic-authenticated-evidence")
    return grant_id, delivery.credential


def debt(tenant, customer, reference=None, **changes):
    now = timezone.now()
    reference = reference or uuid4().hex
    creditor = Creditor.objects.create(
        tenant=tenant,
        external_reference=uuid4().hex,
        legal_name="Synthetic Legal",
        display_name="Synthetic Bank",
        created_at=now,
        updated_at=now,
    )
    portfolio = Portfolio.objects.create(
        id=uuid4(),
        tenant=tenant,
        creditor=creditor,
        external_reference=uuid4().hex,
        name="Synthetic",
        created_at=now,
        updated_at=now,
    )
    contract = Contract.objects.create(
        id=uuid4(),
        tenant=tenant,
        creditor=creditor,
        customer=customer,
        external_reference=uuid4().hex,
        created_at=now,
        updated_at=now,
    )
    fields = dict(
        id=uuid4(),
        tenant=tenant,
        creditor=creditor,
        contract=contract,
        portfolio=portfolio,
        external_reference=reference,
        original_amount=Decimal("100"),
        outstanding_amount=Decimal("120"),
        currency="BRL",
        due_date=date(2026, 8, 10),
        status="OPEN",
        balance_version=1,
        created_at=now,
        updated_at=now,
    )
    fields.update(changes)
    row = Debt.objects.create(**fields)
    DebtBalanceVersion.objects.create(
        id=uuid4(),
        tenant=tenant,
        debt=row,
        version=1,
        outstanding_amount=row.outstanding_amount,
        currency="BRL",
        status="OPEN",
        source="INITIAL_REGISTRATION",
        occurred_at=now,
    )
    return row


@pytest.fixture
def world():
    now = timezone.now()
    tenants = [
        Tenant.objects.create(name="Synthetic", slug=uuid4().hex, created_at=now, updated_at=now)
        for _ in range(2)
    ]
    customers = [
        Customer.objects.create(
            id=uuid4(),
            tenant=tenant,
            full_name="Synthetic Consumer",
            cpf_fingerprint=uuid4().hex * 2,
            cpf_key_version="v1",
            created_at=now,
            updated_at=now,
        )
        for tenant in [tenants[0], tenants[0], tenants[1]]
    ]
    return *tenants, *customers


@pytest.fixture
def consumer_client(settings, monkeypatch):
    # Only test composition can enable the endpoints; AppConfig rejects startup enablement.
    settings.CONSUMER_ACCESS_ENABLED = True
    settings.CONSUMER_COOKIE_SECURE = False
    settings.CONSUMER_RATE_HMAC_KEY = "synthetic-consumer-rate-key-000001"
    monkeypatch.setattr(
        "modules.consumer_access.infrastructure.security.rate_limiter.RedisConsumerRateLimiter.consume",
        lambda *args, **kwargs: None,
    )
    client = APIClient(enforce_csrf_checks=True)
    csrf = client.get("/api/v1/consumer/auth/csrf/").json()["csrf_token"]
    client.credentials(HTTP_X_CSRFTOKEN=csrf)
    return client


def login(client, tenant, customer):
    csrf = client.get("/api/v1/consumer/auth/csrf/").json()["csrf_token"]
    client.credentials(HTTP_X_CSRFTOKEN=csrf)
    _, token = issue(tenant, customer)
    response = client.post("/api/v1/consumer/auth/exchange/", {"token": token}, format="json")
    assert response.status_code == 200, response.content
    return response
