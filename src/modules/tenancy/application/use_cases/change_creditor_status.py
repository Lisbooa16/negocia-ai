from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class ChangeCreditorStatus:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(self, tenant_id: UUID, creditor_id: UUID, status: CreditorStatus) -> Creditor:
        creditor = self.creditors.get_by_id(tenant_id, creditor_id)
        self.tenants.get_by_id(tenant_id).ensure_active()
        return self.creditors.update_status(
            tenant_id, creditor_id, creditor.change_status(status).status
        )
