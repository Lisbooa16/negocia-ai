from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.domain.entities import Tenant


class CreateTenant:
    def __init__(self, tenants: TenantRepository) -> None:
        self.tenants = tenants

    def execute(self, name: str, slug: str) -> Tenant:
        return self.tenants.create(Tenant.create(name, slug))
