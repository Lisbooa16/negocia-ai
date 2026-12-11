from dataclasses import replace
from decimal import Decimal

from modules.policy.domain.policy_candidate import CandidateSearchStatus, PolicyCandidateSet
from modules.policy.domain.policy_resolver import PolicyResolver
from tests.unit.policy.helpers import terms
from tests.unit.policy.test_candidates import candidate, selection


def resolution(balance="5000.00", **changes):
    context = replace(selection(), outstanding_amount=Decimal(balance))
    row = candidate(context)
    configured = terms(
        discount_initial_pct=Decimal("52"),
        discount_max_pct=Decimal("99.99"),
        min_down_payment_pct=Decimal("0"),
        min_installment_amount=Decimal("0.01"),
    )
    row = replace(
        row, policy_version=replace(row.policy_version, terms=replace(configured, **changes))
    )
    return PolicyResolver().resolve(
        PolicyCandidateSet(context, (row,), CandidateSearchStatus.FOUND)
    )
