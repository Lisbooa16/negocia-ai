from dataclasses import dataclass, field
from enum import StrEnum

from .exceptions import InvalidPolicyError
from .policy_candidate import (
    CandidateSearchStatus,
    DebtIneligibilityReason,
    PolicyCandidate,
    PolicyCandidateSet,
)
from .selection_context import PolicySelectionContext


class PolicyResolutionStatus(StrEnum):
    SELECTED = "SELECTED"
    NO_APPLICABLE_POLICY = "NO_APPLICABLE_POLICY"
    POLICY_CONFLICT = "POLICY_CONFLICT"
    DEBT_NOT_ELIGIBLE = "DEBT_NOT_ELIGIBLE"


class PolicyResolutionReason(StrEnum):
    NO_APPLICABLE_POLICY = "NO_APPLICABLE_POLICY"
    POLICY_CONFLICT = "POLICY_CONFLICT"


@dataclass(frozen=True, slots=True)
class PolicyResolution:
    """Immutable evaluation snapshot, never a lasting authorization credential.

    Technical debt identity, business date, as_of and balance_version live in
    context; root/version identity, priority, criteria and terms live in selected.
    """

    status: PolicyResolutionStatus
    context: PolicySelectionContext | None = field(repr=False)
    selected: PolicyCandidate | None = field(default=None, repr=False)
    reason: PolicyResolutionReason | DebtIneligibilityReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, PolicyResolutionStatus):
            raise InvalidPolicyError("Typed resolution status required")
        if self.status == PolicyResolutionStatus.DEBT_NOT_ELIGIBLE:
            if not isinstance(self.reason, DebtIneligibilityReason):
                raise InvalidPolicyError("Original debt ineligibility reason required")
            PolicyCandidateSet(
                self.context, (), CandidateSearchStatus.DEBT_NOT_ELIGIBLE, self.reason
            )
            if self.selected is not None:
                raise InvalidPolicyError("Ineligible result cannot select a candidate")
        elif self.status == PolicyResolutionStatus.SELECTED:
            if self.selected is None or self.reason is not None:
                raise InvalidPolicyError("Selected candidate without rejection required")
            PolicyCandidateSet(self.context, (self.selected,), CandidateSearchStatus.FOUND)
        else:
            if (
                self.selected is not None
                or not isinstance(self.reason, PolicyResolutionReason)
                or self.reason.value != self.status.value
            ):
                raise InvalidPolicyError("Controlled rejection without candidate required")
            PolicyCandidateSet(self.context, (), CandidateSearchStatus.NO_APPLICABLE_POLICY)
