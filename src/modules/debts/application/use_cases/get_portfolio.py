from uuid import UUID

from modules.debts.application.ports.portfolio_repository import PortfolioRepository
from modules.debts.domain.portfolio import Portfolio
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetPortfolio:
    def __init__(self, portfolios: PortfolioRepository) -> None:
        self.portfolios = portfolios

    def execute(self, context: TenantContext, portfolio_id: UUID) -> Portfolio:
        require_context(context)
        return self.portfolios.get_by_id(context, portfolio_id)
