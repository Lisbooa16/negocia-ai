from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor


class GetCreditor:
    def __init__(self, creditors: CreditorRepository) -> None:
        self.creditors = creditors

    def execute(self, context: TenantContext, creditor_id: UUID) -> Creditor:
        require_context(context)
        return self.creditors.get_by_id(context, creditor_id)
