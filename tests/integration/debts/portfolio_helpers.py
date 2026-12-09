from uuid import uuid4

from modules.debts.application.use_cases.create_portfolio import CreatePortfolio
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)


def creditor(tenant):
    return DjangoCreditorRepository().create(
        TenantContext(tenant.id), Creditor.create(tenant.id, uuid4().hex, "Credor Exemplo")
    )


def create(tenant, parent=None, actor=None, reference="portfolio-001", name="Carteira Exemplo"):
    parent = parent if parent is not None else creditor(tenant)
    return CreatePortfolio(DjangoPortfolioRepository()).execute(
        TenantContext(tenant.id, actor.pk if actor else None), parent.id, reference, name
    )


def url(tenant, row=None):
    return f"/api/v1/tenants/{tenant.id}/portfolios/" + (f"{row.id}/" if row else "")
