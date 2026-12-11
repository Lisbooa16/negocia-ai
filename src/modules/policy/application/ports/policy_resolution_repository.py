from typing import Protocol
from uuid import UUID

from modules.policy.domain.policy_resolution import PolicyResolution
from modules.tenancy.application.tenant_context import TenantContext


class PolicyResolutionRepository(Protocol):
    def resolve_for_debt(self, context: TenantContext, debt_id: UUID) -> PolicyResolution: ...
