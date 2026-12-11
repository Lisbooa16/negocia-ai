import logging
from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from django.db import DatabaseError, connection

from modules.audit.domain.enums import AuditAction, AuditTargetType
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_id, correlation_scope
from modules.audit.infrastructure.service import record
from modules.debts.domain.exceptions import DebtNotFoundError, FinancialStateUnavailableError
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
from modules.tenancy.domain.exceptions import InvalidTenantContextError, TenantContextRequiredError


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
        with correlation_scope(correlation_id()):
            try:
                require_context(context)
                identity(debt_id)
                if context.actor_id is None:
                    raise AccessDeniedError()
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
            except AccessDeniedError as exc:
                self._best_effort(
                    AuditAction.ACCESS_DENIED, "role" if exc.reason == "role" else "membership"
                )
                raise
            except DebtNotFoundError:
                self._best_effort(AuditAction.ACCESS_DENIED, "scope")
                raise
            except (InvalidTenantContextError, TenantContextRequiredError):
                self._best_effort(AuditAction.ACCESS_DENIED, "invalid_context")
                raise
            except (
                FinancialStateUnavailableError,
                PolicyStateUnavailableError,
                DatabaseError,
                AuditUnavailableError,
            ):
                self._best_effort(AuditAction.POLICY_RESOLVE, "persistence_failure")
                raise

    @staticmethod
    def _best_effort(action: AuditAction, result: str) -> None:
        # Called only after the authorized boundary has unwound. Do not write
        # into a broken caller transaction, or assert identity/scope/target for
        # an unsuccessful operation. Secondary failure never replaces its cause.
        if connection.needs_rollback:
            return
        try:
            record(action, result=result)
        except Exception:
            logging.getLogger("negocia.audit").error(
                "resolution_failure_audit_unavailable correlation_id=%s", correlation_id()
            )
