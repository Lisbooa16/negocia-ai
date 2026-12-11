from typing import Protocol
from uuid import UUID

from modules.policy.domain.policy_candidate import PolicyCandidateSet
from modules.tenancy.application.tenant_context import TenantContext


class PolicyCandidateRepository(Protocol):
    def find_for_debt(self, context: TenantContext, debt_id: UUID) -> PolicyCandidateSet: ...
