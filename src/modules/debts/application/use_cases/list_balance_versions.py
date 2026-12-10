from uuid import UUID

from modules.debts.application.ports.balance_repository import BalanceRepository, BalanceVersionPage
from modules.debts.domain.contract import validate_identity
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ListBalanceVersions:
    def __init__(self, repository: BalanceRepository) -> None:
        self.repository = repository

    def execute(
        self, context: TenantContext, debt_id: UUID, offset: int = 0, limit: int = 20
    ) -> BalanceVersionPage:
        require_context(context)
        validate_identity(debt_id)
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        return self.repository.list_versions(context, debt_id, offset, limit)
