from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor


class CreateCreditor:
    def __init__(self, tenants: TenantRepository, creditors: CreditorRepository) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(
        self,
        context: TenantContext,
        external_reference: str,
        legal_name: str,
        display_name: str = "",
    ) -> Creditor:
        require_context(context)
        self.tenants.get_by_id(context.tenant_id).ensure_active()
        return self.creditors.create(
            context,
            Creditor.create(context.tenant_id, external_reference, legal_name, display_name),
        )
