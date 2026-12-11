from uuid import UUID

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.application.use_cases.list_policies import validate_page
from modules.policy.application.version_commands import (
    VersionFilters,
    VersionPage,
)
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ListPolicyVersions:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        policy_id: UUID,
        filters: VersionFilters,
        offset: int = 0,
        limit: int = 20,
    ) -> VersionPage:
        require_context(context)
        identity(policy_id)
        filters.__post_init__()
        validate_page(offset, limit)
        return self.policies.list_versions(context, policy_id, filters, offset, limit)
