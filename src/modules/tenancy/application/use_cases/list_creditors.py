from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class ListCreditors:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(self, tenant_id: UUID, status: CreditorStatus | None = None) -> list[Creditor]:
        self.tenants.get_by_id(tenant_id)
        return self.creditors.list_by_tenant(tenant_id, status)
