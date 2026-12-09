from uuid import UUID

from modules.debts.application.ports.contract_repository import ContractRepository
from modules.debts.domain.contract import Contract
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreateContract:
    def __init__(self, repository: ContractRepository) -> None:
        self.repository = repository

    def execute(
        self, context: TenantContext, creditor_id: UUID, customer_id: UUID, external_reference: str
    ) -> Contract:
        require_context(context)
        return self.repository.create(
            context,
            Contract.create(context.tenant_id, creditor_id, customer_id, external_reference),
        )
