from uuid import UUID

from modules.debts.application.ports.import_repository import ImportRepository
from modules.debts.domain.import_batch import ImportBatch
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetImportBatch:
    def __init__(self, repository: ImportRepository) -> None:
        self.repository = repository

    def execute(self, context: TenantContext, portfolio_id: UUID, batch_id: UUID) -> ImportBatch:
        require_context(context)
        return self.repository.get(context, portfolio_id, batch_id)
