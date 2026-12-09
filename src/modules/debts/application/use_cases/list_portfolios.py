from modules.debts.application.ports.portfolio_repository import (
    PortfolioFilters,
    PortfolioPage,
    PortfolioRepository,
)
from modules.debts.domain.exceptions import InvalidPortfolioError
from modules.tenancy.application.tenant_context import TenantContext, require_context


def validate_page(offset: int, limit: int) -> None:
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise InvalidPortfolioError("Invalid pagination")


class ListPortfolios:
    def __init__(self, portfolios: PortfolioRepository) -> None:
        self.portfolios = portfolios

    def execute(
        self,
        context: TenantContext,
        filters: PortfolioFilters | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> PortfolioPage:
        require_context(context)
        filters = filters if filters is not None else PortfolioFilters()
        filters.__post_init__()
        validate_page(offset, limit)
        return self.portfolios.list_page(context, filters, offset, limit)
