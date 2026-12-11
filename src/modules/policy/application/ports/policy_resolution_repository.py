from typing import Protocol
from uuid import UUID

from modules.policy.domain.policy_resolution import PolicyResolution
from modules.tenancy.application.tenant_context import TenantContext


class PolicyResolutionRepository(Protocol):
    """Validate authority, audit operational denials, and audit business results.

    Context construction is never proof of access. Implementations must validate
    context before resource queries and revalidate permission under locks.
    """

    def resolve_for_debt(self, context: TenantContext, debt_id: UUID) -> PolicyResolution: ...
