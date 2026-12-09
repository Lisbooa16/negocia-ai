from uuid import UUID

from modules.debts.application.ports.portfolio_repository import PortfolioRepository
from modules.debts.domain.portfolio import Portfolio
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreatePortfolio:
    def __init__(self, portfolios: PortfolioRepository) -> None:
        self.portfolios = portfolios

    def execute(
        self, context: TenantContext, creditor_id: UUID, external_reference: str, name: str
    ) -> Portfolio:
        require_context(context)
        return self.portfolios.create(
            context, Portfolio.create(context.tenant_id, creditor_id, external_reference, name)
        )
