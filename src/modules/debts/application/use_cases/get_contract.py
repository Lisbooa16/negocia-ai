from uuid import UUID

from modules.debts.application.ports.contract_repository import ContractRepository
from modules.debts.domain.contract import Contract
from modules.debts.domain.exceptions import ContractNotFoundError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetContract:
    def __init__(self, repository: ContractRepository) -> None:
        self.repository = repository

    def execute(self, context: TenantContext, contract_id: UUID) -> Contract:
        require_context(context)
        if not isinstance(contract_id, UUID):
            raise ContractNotFoundError("Resource not found")
        return self.repository.get_by_id(context, contract_id)
