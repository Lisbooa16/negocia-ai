from modules.debts.application.ports.contract_repository import (
    ContractFilters,
    ContractPage,
    ContractRepository,
)
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ListContracts:
    def __init__(self, repository: ContractRepository) -> None:
        self.repository = repository

    def execute(
        self,
        context: TenantContext,
        filters: ContractFilters | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> ContractPage:
        require_context(context)
        filters = filters if filters is not None else ContractFilters()
        filters.__post_init__()
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        return self.repository.list_page(context, filters, offset, limit)
