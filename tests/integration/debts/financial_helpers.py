from datetime import date
from decimal import Decimal

from modules.debts.application.use_cases.create_contract import CreateContract
from modules.debts.application.use_cases.create_debt import CreateDebt
from modules.debts.domain.monetary_amount import Currency
from modules.debts.infrastructure.repositories.django_contract_repository import (
    DjangoContractRepository,
)
from modules.debts.infrastructure.repositories.django_debt_repository import DjangoDebtRepository
from modules.tenancy.application.tenant_context import TenantContext

from .conftest import create as customer
from .portfolio_helpers import create as portfolio
from .portfolio_helpers import creditor


def setup(tenant, actor=None):
    parent = creditor(tenant)
    consumer = customer(tenant, actor)
    grouping = portfolio(tenant, parent, actor)
    contract = create_contract(tenant, parent, consumer, actor)
    return parent, consumer, grouping, contract


def create_contract(tenant, parent, consumer, actor=None, reference="contract-001"):
    return CreateContract(DjangoContractRepository()).execute(
        TenantContext(tenant.id, actor.pk if actor else None), parent.id, consumer.id, reference
    )


def create_debt(tenant, contract, grouping, actor=None, reference="debt-001"):
    return CreateDebt(DjangoDebtRepository()).execute(
        TenantContext(tenant.id, actor.pk if actor else None),
        contract.id,
        grouping.id,
        reference,
        Decimal("5000.00"),
        Decimal("5500.00"),
        Currency.BRL,
        date(2026, 8, 10),
    )


def url(tenant, kind, row=None):
    return f"/api/v1/tenants/{tenant.id}/{kind}s/" + (f"{row.id}/" if row else "")


def payload(kind, parent, consumer, grouping, contract):
    if kind == "contract":
        return dict(
            creditor_id=str(parent.id),
            customer_id=str(consumer.id),
            external_reference="contract-new",
        )
    return dict(
        contract_id=str(contract.id),
        portfolio_id=str(grouping.id),
        external_reference="debt-new",
        original_amount="5000.00",
        outstanding_amount="5500.00",
        currency="BRL",
        due_date="2026-08-10",
    )
