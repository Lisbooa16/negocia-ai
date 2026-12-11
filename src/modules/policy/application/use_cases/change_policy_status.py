from uuid import UUID

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_version import PolicyAggregate
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ChangePolicyStatus:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        policy_id: UUID,
        enabled: bool,
    ) -> PolicyAggregate:
        require_context(context)
        identity(policy_id)
        if type(enabled) is not bool:
            raise InvalidPolicyError("Boolean required")
        return self.policies.change_status(context, policy_id, enabled)
