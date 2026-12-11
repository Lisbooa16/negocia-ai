from uuid import UUID

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.domain.policy_version import NegotiationPolicyVersion
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetPolicyVersion:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        policy_id: UUID,
        version_id: UUID,
    ) -> NegotiationPolicyVersion:
        require_context(context)
        identity(policy_id)
        identity(version_id)
        return self.policies.get_version(context, policy_id, version_id)
