"""Internal/CLI boundary only; NEG-18 must authorize HTTP selectors separately."""

from uuid import UUID

from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError


class ResolveOperationalContext:
    def __init__(self, tenants: TenantRepository) -> None:
        self.tenants = tenants

    def execute(self, tenant_id: UUID | str) -> TenantContext:
        try:
            identifier = tenant_id if isinstance(tenant_id, UUID) else UUID(tenant_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise InvalidTenantContextError("tenant_id must be a UUID") from exc
        self.tenants.get_by_id(identifier).ensure_active()
        # No authenticated actor exists in this operational path.
        return TenantContext(identifier)
