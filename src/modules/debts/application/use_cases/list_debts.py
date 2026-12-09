from modules.debts.application.ports.debt_repository import DebtFilters, DebtPage, DebtRepository
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ListDebts:
    def __init__(self, repository: DebtRepository) -> None:
        self.repository = repository

    def execute(
        self,
        context: TenantContext,
        filters: DebtFilters | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> DebtPage:
        require_context(context)
        filters = filters if filters is not None else DebtFilters()
        filters.__post_init__()
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        return self.repository.list_page(context, filters, offset, limit)
