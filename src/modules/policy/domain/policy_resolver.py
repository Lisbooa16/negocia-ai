from .exceptions import InvalidPolicyError
from .policy_candidate import (
    CandidateSearchStatus,
    PolicyCandidateSet,
    PolicyScope,
)
from .policy_resolution import PolicyResolution, PolicyResolutionReason, PolicyResolutionStatus


class PolicyResolver:
    """Resolve in O(n), using only a validated snapshot and no arbitrary tie break."""

    def resolve(self, candidates: PolicyCandidateSet) -> PolicyResolution:
        if not isinstance(candidates, PolicyCandidateSet):
            raise InvalidPolicyError("Typed candidate set required")
        candidates.__post_init__()
        if candidates.status == CandidateSearchStatus.DEBT_NOT_ELIGIBLE:
            return PolicyResolution(
                PolicyResolutionStatus.DEBT_NOT_ELIGIBLE, None, reason=candidates.reason
            )
        winner = None
        highest = (-1, -1)
        count = 0
        for candidate in candidates.candidates:
            rank = (
                int(candidate.scope == PolicyScope.PORTFOLIO),
                candidate.policy_version.priority,
            )
            if rank > highest:
                highest, winner, count = rank, candidate, 1
            elif rank == highest:
                count += 1
        if winner is None:
            return PolicyResolution(
                PolicyResolutionStatus.NO_APPLICABLE_POLICY,
                candidates.context,
                reason=PolicyResolutionReason.NO_APPLICABLE_POLICY,
            )
        if count > 1:
            return PolicyResolution(
                PolicyResolutionStatus.POLICY_CONFLICT,
                candidates.context,
                reason=PolicyResolutionReason.POLICY_CONFLICT,
            )
        return PolicyResolution(PolicyResolutionStatus.SELECTED, candidates.context, winner)
