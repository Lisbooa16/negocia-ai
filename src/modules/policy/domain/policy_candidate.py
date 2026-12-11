from dataclasses import dataclass, field
from enum import StrEnum

from .exceptions import InvalidPolicyError
from .policy import NegotiationPolicy
from .policy_version import NegotiationPolicyVersion, PolicyAggregate, PolicyVersionStatus
from .selection_context import PolicySelectionContext


class PolicyScope(StrEnum):
    CREDITOR = "CREDITOR"
    PORTFOLIO = "PORTFOLIO"


class CandidateSearchStatus(StrEnum):
    FOUND = "FOUND"
    NO_APPLICABLE_POLICY = "NO_APPLICABLE_POLICY"
    DEBT_NOT_ELIGIBLE = "DEBT_NOT_ELIGIBLE"


class DebtIneligibilityReason(StrEnum):
    INACTIVE_CREDITOR = "INACTIVE_CREDITOR"
    INACTIVE_PORTFOLIO = "INACTIVE_PORTFOLIO"
    CLOSED_DEBT = "CLOSED_DEBT"
    NON_POSITIVE_BALANCE = "NON_POSITIVE_BALANCE"
    UNSUPPORTED_CURRENCY = "UNSUPPORTED_CURRENCY"


@dataclass(frozen=True, slots=True)
class PolicyCandidate:
    policy: NegotiationPolicy
    policy_version: NegotiationPolicyVersion = field(repr=False)
    scope: PolicyScope

    def __post_init__(self) -> None:
        PolicyAggregate(self.policy, self.policy_version)
        expected = (
            PolicyScope.CREDITOR if self.policy.portfolio_id is None else PolicyScope.PORTFOLIO
        )
        if (
            not isinstance(self.scope, PolicyScope)
            or self.scope != expected
            or not self.policy.enabled
            or self.policy_version.status != PolicyVersionStatus.PUBLISHED
        ):
            raise InvalidPolicyError("Inconsistent candidate")


@dataclass(frozen=True, slots=True)
class PolicyCandidateSet:
    # Ineligible debts may have zero balances or unsupported currencies and cannot
    # be represented by a valid selection context. They retain a controlled reason.
    context: PolicySelectionContext | None
    candidates: tuple[PolicyCandidate, ...]
    status: CandidateSearchStatus
    reason: DebtIneligibilityReason | None = None

    def __post_init__(self) -> None:
        if type(self.candidates) is not tuple or not isinstance(self.status, CandidateSearchStatus):
            raise InvalidPolicyError("Typed immutable result required")
        if self.status == CandidateSearchStatus.DEBT_NOT_ELIGIBLE:
            if (
                self.context is not None
                or self.candidates
                or not isinstance(self.reason, DebtIneligibilityReason)
            ):
                raise InvalidPolicyError("Inconsistent ineligible result")
            return
        if not isinstance(self.context, PolicySelectionContext) or self.reason is not None:
            raise InvalidPolicyError("Selection context required")
        self.context.__post_init__()
        if (self.status == CandidateSearchStatus.FOUND) != bool(self.candidates):
            raise InvalidPolicyError("Inconsistent search status")
        seen = set()
        for candidate in self.candidates:
            if not isinstance(candidate, PolicyCandidate):
                raise InvalidPolicyError("Typed candidate required")
            candidate.__post_init__()
            policy, version = candidate.policy, candidate.policy_version
            if (
                policy.id in seen
                or policy.tenant_id != self.context.tenant_id
                or policy.creditor_id != self.context.creditor_id
                or policy.portfolio_id not in (None, self.context.portfolio_id)
                or version.effective_from is None
                or version.effective_from > self.context.as_of
                or (
                    version.effective_until is not None
                    and self.context.as_of >= version.effective_until
                )
                or not version.criteria.matches(
                    overdue_days=self.context.overdue_days,
                    outstanding_amount=self.context.outstanding_amount,
                )
            ):
                raise InvalidPolicyError("Candidate outside selection context")
            seen.add(policy.id)
