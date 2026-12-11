from uuid import UUID

from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.ports.policy_resolution_repository import PolicyResolutionRepository
from modules.policy.domain.policy_resolution import PolicyResolution
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ResolveApplicablePolicy:
    """Public internal operation: adapters must select, resolve and audit atomically."""

    def __init__(self, repository: PolicyResolutionRepository) -> None:
        self.repository = repository

    def execute(self, context: TenantContext, debt_id: UUID) -> PolicyResolution:
        require_context(context)
        if context.actor_id is None:
            raise AccessDeniedError()
        identity(debt_id)
        return self.repository.resolve_for_debt(context, debt_id)
