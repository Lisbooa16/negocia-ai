from decimal import Decimal

from modules.debts.domain.balance_update import BalanceUpdateCommand
from modules.debts.domain.balance_version import BalanceReason, BalanceSource
from modules.debts.domain.debt import DebtStatus
from modules.debts.infrastructure.repositories.django_balance_repository import (
    DjangoBalanceRepository,
)
from modules.tenancy.application.tenant_context import TenantContext


def payload(**overrides):
    return (
        dict(
            expected_version=1,
            external_update_reference="update-001",
            outstanding_amount="4500.00",
            status="OPEN",
            source="EXTERNAL",
            reason_code="CREDITOR_BALANCE_UPDATE",
        )
        | overrides
    )


def update(tenant, actor, debt, **overrides):
    data = payload(**overrides)
    command = BalanceUpdateCommand(
        data["expected_version"],
        data["external_update_reference"],
        DebtStatus(data["status"]),
        Decimal(data["outstanding_amount"]) if data.get("outstanding_amount") is not None else None,
        BalanceSource(data["source"]),
        BalanceReason(data["reason_code"]),
    )
    return DjangoBalanceRepository().apply_update(
        TenantContext(tenant.id, actor.pk), debt.id, command
    )


def url(tenant, debt, history=False):
    return f"/api/v1/tenants/{tenant.id}/debts/{debt.id}/balance-{'versions' if history else 'updates'}/"
