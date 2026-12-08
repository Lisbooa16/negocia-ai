"""Explicit operation scope. Construction alone never establishes authorization."""

from dataclasses import dataclass
from uuid import UUID

from modules.tenancy.domain.exceptions import (
    InvalidTenantContextError,
    TenantContextRequiredError,
)


@dataclass(frozen=True, slots=True)
class TenantContext:
    tenant_id: UUID
    actor_id: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, UUID):
            raise InvalidTenantContextError("tenant_id must be a UUID")
        if self.actor_id is not None and (type(self.actor_id) is not int or self.actor_id <= 0):
            raise InvalidTenantContextError("actor_id must be a positive integer")


def require_context(context: TenantContext) -> TenantContext:
    """Reject raw selectors, None and malformed contexts before resource queries."""
    if context is None:
        raise TenantContextRequiredError("Tenant context is required")
    if not isinstance(context, TenantContext):
        raise InvalidTenantContextError("Expected an explicit TenantContext")
    context.__post_init__()
    return context
