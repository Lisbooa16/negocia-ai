from typing import Protocol
from uuid import UUID

from modules.debts.domain.import_batch import ImportBatch, ImportResult
from modules.debts.domain.import_row import ImportRow
from modules.tenancy.application.tenant_context import TenantContext


class ImportRepository(Protocol):
    def commit(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        key: str,
        fingerprint: str,
        version: str,
        rows: tuple[ImportRow, ...],
    ) -> ImportResult: ...
    def get(self, context: TenantContext, portfolio_id: UUID, batch_id: UUID) -> ImportBatch: ...
