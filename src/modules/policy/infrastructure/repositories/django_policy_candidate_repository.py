from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings

from modules.debts.domain.exceptions import DebtNotFoundError, FinancialStateUnavailableError
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.policy.domain.exceptions import InvalidPolicyError, PolicyStateUnavailableError
from modules.policy.domain.policy_candidate import (
    CandidateSearchStatus,
    DebtIneligibilityReason,
    PolicyCandidateSet,
)
from modules.policy.domain.selection_context import PolicySelectionContext
from modules.policy.domain.validation import identity, utc
from modules.policy.infrastructure.repositories.candidate_selection import select_policy_candidates
from modules.policy.infrastructure.repositories.django_policy_repository import scope
from modules.policy.infrastructure.repositories.policy_history import validate_histories
from modules.shared.domain.currency import Currency
from modules.tenancy.application.tenant_context import TenantContext, require_context

MAX_POLICIES_PER_EVALUATION = 1000


class DjangoPolicyCandidateRepository:
    """One Tenant-first authorization boundary through immutable result creation."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self.clock = clock or (lambda: datetime.now(UTC))

    def find_for_debt(self, context: TenantContext, debt_id: UUID) -> PolicyCandidateSet:
        require_context(context)
        identity(debt_id)
        if context.actor_id is None:
            raise AccessDeniedError()
        with authorized_operation(
            context.actor_id, str(context.tenant_id), "policy:candidates:read", write=True
        ):
            debt = (
                Debt.objects.filter(tenant_id=context.tenant_id, pk=debt_id)
                .select_related("creditor", "portfolio", "contract__customer")
                .first()
            )
            if debt is None:
                raise DebtNotFoundError("Debt not found")
            if (
                debt.creditor.tenant_id != context.tenant_id
                or debt.portfolio.tenant_id != context.tenant_id
                or debt.portfolio.creditor_id != debt.creditor_id
                or debt.contract.tenant_id != context.tenant_id
                or debt.contract.creditor_id != debt.creditor_id
                or debt.contract.customer.tenant_id != context.tenant_id
            ):
                raise FinancialStateUnavailableError("Financial relationships unavailable")
            snapshot = (
                DebtBalanceVersion.objects.filter(tenant_id=context.tenant_id, debt_id=debt_id)
                .order_by("-version")
                .first()
            )
            if snapshot is None or any(
                getattr(debt, projection) != getattr(snapshot, field)
                for projection, field in (
                    ("balance_version", "version"),
                    ("outstanding_amount", "outstanding_amount"),
                    ("currency", "currency"),
                    ("status", "status"),
                )
            ):
                raise FinancialStateUnavailableError("Financial state unavailable")
            now = self.clock()
            try:
                utc(now)
            except InvalidPolicyError:
                raise PolicyStateUnavailableError("Inconsistent selection clock") from None
            if now < max(debt.updated_at, snapshot.occurred_at):
                raise FinancialStateUnavailableError("Inconsistent financial evaluation clock")
            reason = self._ineligibility(debt)
            if reason is not None:
                return PolicyCandidateSet(None, (), CandidateSearchStatus.DEBT_NOT_ELIGIBLE, reason)
            try:
                selection = PolicySelectionContext(
                    context.tenant_id,
                    debt.id,
                    debt.creditor_id,
                    debt.portfolio_id,
                    debt.outstanding_amount,
                    Currency(debt.currency),
                    debt.balance_version,
                    debt.due_date,
                    now.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date(),
                    now,
                )
            except (InvalidPolicyError, ValueError, TypeError):
                raise FinancialStateUnavailableError("Financial state unavailable") from None
            return self._select(context, selection)

    @staticmethod
    def _ineligibility(debt):
        if debt.creditor.status != "ACTIVE":
            return DebtIneligibilityReason.INACTIVE_CREDITOR
        if debt.portfolio.status != "ACTIVE":
            return DebtIneligibilityReason.INACTIVE_PORTFOLIO
        if debt.status != "OPEN":
            return DebtIneligibilityReason.CLOSED_DEBT
        if debt.outstanding_amount <= 0:
            return DebtIneligibilityReason.NON_POSITIVE_BALANCE
        if debt.currency != "BRL":
            return DebtIneligibilityReason.UNSUPPORTED_CURRENCY
        return None

    @staticmethod
    def _select(context, selection):
        return select_policy_candidates(
            context.tenant_id,
            selection,
            roots_query=scope(context),
            history_validator=lambda policies: validate_histories(context, policies),
            limit=MAX_POLICIES_PER_EVALUATION,
        )
