from uuid import UUID

from modules.debts.application.ports.import_repository import ImportRepository
from modules.debts.domain.contract import technical_reference, validate_identity
from modules.debts.domain.import_batch import ImportResult
from modules.debts.domain.import_row import ImportRow
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ImportPortfolio:
    def __init__(self, repository: ImportRepository) -> None:
        self.repository = repository

    def execute(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        key: str,
        fingerprint: str,
        version: str,
        rows: tuple[ImportRow, ...],
    ) -> ImportResult:
        require_context(context)
        validate_identity(portfolio_id)
        return self.repository.commit(
            context, portfolio_id, technical_reference(key), fingerprint, version, rows
        )
