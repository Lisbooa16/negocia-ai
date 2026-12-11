from uuid import UUID

from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.ports.policy_candidate_repository import PolicyCandidateRepository
from modules.policy.domain.policy_candidate import PolicyCandidateSet
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class FindApplicablePolicies:
    def __init__(self, repository: PolicyCandidateRepository) -> None:
        self.repository = repository

    def execute(self, context: TenantContext, debt_id: UUID) -> PolicyCandidateSet:
        require_context(context)
        if context.actor_id is None:
            raise AccessDeniedError()
        identity(debt_id)
        return self.repository.find_for_debt(context, debt_id)
