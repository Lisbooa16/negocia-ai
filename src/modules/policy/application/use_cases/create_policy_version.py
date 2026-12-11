from uuid import UUID

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.application.version_commands import (
    CreateVersionCommand,
)
from modules.policy.domain.policy_version import NegotiationPolicyVersion
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreatePolicyVersion:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        policy_id: UUID,
        command: CreateVersionCommand,
    ) -> NegotiationPolicyVersion:
        require_context(context)
        identity(policy_id)
        command.__post_init__()
        return self.policies.create_version(context, policy_id, command)
