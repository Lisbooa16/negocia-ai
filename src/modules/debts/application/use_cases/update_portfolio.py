from uuid import UUID

from modules.debts.application.ports.portfolio_repository import PortfolioRepository
from modules.debts.domain.exceptions import InvalidPortfolioError
from modules.debts.domain.portfolio import (
    Portfolio,
    PortfolioStatus,
    normalize_name,
    portfolio_status,
)
from modules.tenancy.application.tenant_context import TenantContext, require_context


class UpdatePortfolio:
    def __init__(self, portfolios: PortfolioRepository) -> None:
        self.portfolios = portfolios

    def execute(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        name: str | None = None,
        status: PortfolioStatus | None = None,
    ) -> Portfolio:
        require_context(context)
        if name is None and status is None:
            raise InvalidPortfolioError("Empty update")
        return self.portfolios.update(
            context,
            portfolio_id,
            normalize_name(name) if name is not None else None,
            portfolio_status(status) if status is not None else None,
        )
