from uuid import UUID

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.domain.entities import Creditor


class CreateCreditor:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(
        self, tenant_id: UUID, external_reference: str, legal_name: str, display_name: str = ""
    ) -> Creditor:
        self.tenants.get_by_id(tenant_id).ensure_active()
        return self.creditors.create(
            Creditor.create(tenant_id, external_reference, legal_name, display_name)
        )
