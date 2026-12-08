from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class UpdateCreditor:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(
        self,
        context: TenantContext,
        creditor_id: UUID,
        *,
        legal_name: str | None = None,
        display_name: str | None = None,
        status: CreditorStatus | None = None,
    ) -> Creditor:
        require_context(context)
        self.tenants.get_by_id(context.tenant_id).ensure_active()
        return self.creditors.update(
            context,
            creditor_id,
            legal_name=legal_name,
            display_name=display_name,
            status=status,
        )
