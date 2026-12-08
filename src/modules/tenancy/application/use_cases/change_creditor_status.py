from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.domain.exceptions import CreditorNotFoundError


class ChangeCreditorStatus:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(
        self, context: TenantContext, creditor_id: UUID, status: CreditorStatus
    ) -> Creditor:
        require_context(context)
        self.tenants.get_by_id(context.tenant_id).ensure_active()
        creditor = self.creditors.get_by_id(context, creditor_id)
        if creditor.tenant_id != context.tenant_id:
            raise CreditorNotFoundError("Creditor not found")
        return self.creditors.update_status(
            context, creditor_id, creditor.change_status(status).status
        )
