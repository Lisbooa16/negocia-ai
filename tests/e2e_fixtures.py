"""Synthetic fixtures and trusted payment evidence exclusively for browser tests."""

from dataclasses import asdict
from decimal import Decimal

from django.utils import timezone

from modules.payments.domain.contracts import Capabilities
from modules.payments.infrastructure.django.models import FinancialAccount, FinancialConfiguration
from tests.integration.agreements.test_formalization import setup
from tests.integration.consumer_access.conftest import issue, world


def build(mode="success"):
    data = world.__wrapped__()
    policy = (
        {"max_installments": 24, "min_down_payment_pct": Decimal("10")}
        if mode == "installments24"
        else {}
    )
    _, _, command, debt, *_ = setup(
        data, mode="CASH", amount="120.02" if mode == "installments24" else "120", **policy
    )
    account = ("unknown-" if mode == "unknown" else "") + str(debt.creditor_id)
    FinancialAccount.objects.create(
        tenant_id=debt.tenant_id,
        creditor_id=debt.creditor_id,
        provider="synthetic",
        account=account,
    )
    FinancialConfiguration.objects.create(
        tenant_id=debt.tenant_id,
        creditor_id=debt.creditor_id,
        version=1,
        provider="synthetic",
        account=account,
        capabilities=asdict(Capabilities(*([True] * 8))),
        operational=True,
        credential_reference="env:SYNTHETIC",
        webhook_secret_reference="env:SYNTHETIC_WEBHOOK",
        expiration_seconds=600,
        created_at=timezone.now(),
    )
    _, token = issue(data[0], data[2])
    return {
        "grant": token,
        "debt_id": str(debt.id),
        "session_id": str(command.session_id),
        "tenant_id": str(data[0].id),
    }
