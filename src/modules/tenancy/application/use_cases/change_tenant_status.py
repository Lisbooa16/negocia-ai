from uuid import UUID

from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.domain.entities import Tenant
from modules.tenancy.domain.enums import TenantStatus


class ChangeTenantStatus:
    def __init__(self, tenants: TenantRepository) -> None:
        self.tenants = tenants

    def execute(self, tenant_id: UUID, status: TenantStatus) -> Tenant:
        tenant = self.tenants.get_by_id(tenant_id).change_status(status)
        return self.tenants.update_status(tenant_id, tenant.status)
