from .policy import NegotiationPolicy
from .policy_candidate import PolicyCandidate, PolicyScope
from .policy_version import NegotiationPolicyVersion
from .selection_context import PolicySelectionContext


def match_policy(
    policy: NegotiationPolicy,
    version: NegotiationPolicyVersion,
    context: PolicySelectionContext,
) -> PolicyCandidate | None:
    """Evaluate only the already resolved publication; never search older versions."""
    if (
        version.effective_from is None
        or version.effective_from > context.as_of
        or (version.effective_until is not None and context.as_of >= version.effective_until)
        or not version.criteria.matches(
            overdue_days=context.overdue_days, outstanding_amount=context.outstanding_amount
        )
    ):
        return None
    return PolicyCandidate(
        policy,
        version,
        PolicyScope.CREDITOR if policy.portfolio_id is None else PolicyScope.PORTFOLIO,
    )
