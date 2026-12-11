from uuid import UUID

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.domain.policy_version import PolicyAggregate
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetPolicy:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(self, context: TenantContext, policy_id: UUID) -> PolicyAggregate:
        require_context(context)
        identity(policy_id)
        return self.policies.get_by_id(context, policy_id)
