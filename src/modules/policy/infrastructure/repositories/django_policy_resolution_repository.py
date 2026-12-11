import logging
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from django.db import DatabaseError, connection

from modules.audit.domain.enums import AuditTargetType
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_id, correlation_scope
from modules.audit.infrastructure.service import record
from modules.debts.domain.exceptions import FinancialStateUnavailableError
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.policy.application.use_cases.find_applicable_policies import FindApplicablePolicies
from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus
from modules.policy.domain.policy_resolver import PolicyResolver
from modules.policy.domain.validation import identity
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)
from modules.tenancy.application.tenant_context import TenantContext, require_context


class DjangoPolicyResolutionRepository:
    """Retain NEG-31 locks through mandatory audit and the owning commit.

    Nested candidate authorization remains intact. Its savepoint release does not
    release PostgreSQL row locks owned by this outer transaction. With a caller
    transaction, durability and lock release remain subject to that outer commit.
    """

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self.candidates = FindApplicablePolicies(DjangoPolicyCandidateRepository(clock))
        self.resolver = PolicyResolver()

    def resolve_for_debt(self, context: TenantContext, debt_id: UUID) -> PolicyResolution:
        require_context(context)
        identity(debt_id)
        if context.actor_id is None:
            raise AccessDeniedError()
        with correlation_scope(correlation_id()):
            try:
                with authorized_operation(
                    context.actor_id, str(context.tenant_id), "policy:resolve", write=True
                ) as authorized:
                    candidates = self.candidates.execute(authorized, debt_id)
                    resolution = self.resolver.resolve(candidates)
                    selected = resolution.selected
                    record(
                        "policy.resolve",
                        actor_id=authorized.actor_id,
                        tenant_id=authorized.tenant_id,
                        target_type=(
                            AuditTargetType.POLICY_VERSION if selected else AuditTargetType.DEBT
                        ),
                        resource_id=selected.policy_version.id if selected else debt_id,
                        result=(
                            "success"
                            if resolution.status == PolicyResolutionStatus.SELECTED
                            else resolution.status.value.lower()
                        ),
                        mandatory=True,
                    )
                return resolution
            except (
                FinancialStateUnavailableError,
                PolicyStateUnavailableError,
                DatabaseError,
                AuditUnavailableError,
            ):
                # The business savepoint has rolled back. Never claim verified
                # identity or a resource for a failed operation. A broken caller
                # transaction cannot receive a best-effort event safely.
                if not connection.needs_rollback:
                    try:
                        record("policy.resolve", result="persistence_failure")
                    except Exception:
                        logging.getLogger("negocia.audit").error(
                            "resolution_failure_audit_unavailable correlation_id=%s",
                            correlation_id(),
                        )
                raise
