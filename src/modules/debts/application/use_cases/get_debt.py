from uuid import UUID

from modules.debts.application.ports.debt_repository import DebtRepository
from modules.debts.domain.debt import Debt
from modules.debts.domain.exceptions import DebtNotFoundError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetDebt:
    def __init__(self, repository: DebtRepository) -> None:
        self.repository = repository

    def execute(self, context: TenantContext, debt_id: UUID) -> Debt:
        require_context(context)
        if not isinstance(debt_id, UUID):
            raise DebtNotFoundError("Resource not found")
        return self.repository.get_by_id(context, debt_id)
