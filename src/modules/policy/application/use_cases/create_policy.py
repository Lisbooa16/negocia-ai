from datetime import datetime
from uuid import UUID, uuid4

from modules.policy.application.ports.policy_repository import PolicyRepository
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import (
    NegotiationPolicyVersion,
    PolicyAggregate,
    PolicyVersionStatus,
)
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreatePolicy:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        *,
        creditor_id: UUID,
        portfolio_id: UUID | None,
        external_reference: str,
        name: str,
        terms: PolicyTerms,
        criteria: SelectionCriteria,
        priority: int,
        effective_from: datetime | None = None,
        effective_until: datetime | None = None,
    ) -> PolicyAggregate:
        require_context(context)
        if context.actor_id is None:
            raise InvalidPolicyError("Administrative actor required")
        policy = NegotiationPolicy.create(
            context.tenant_id,
            creditor_id,
            portfolio_id,
            external_reference,
            name,
        )
        version = NegotiationPolicyVersion(
            uuid4(),
            context.tenant_id,
            policy.id,
            1,
            PolicyVersionStatus.DRAFT,
            terms,
            criteria,
            priority,
            effective_from,
            effective_until,
            context.actor_id,
            policy.created_at,
        )
        return self.policies.create_with_initial_version(context, policy, version)
