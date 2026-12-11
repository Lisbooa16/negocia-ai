from dataclasses import FrozenInstanceError, replace
from itertools import permutations
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.use_cases.resolve_applicable_policy import ResolveApplicablePolicy
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_candidate import (
    CandidateSearchStatus,
    DebtIneligibilityReason,
    PolicyCandidateSet,
)
from modules.policy.domain.policy_resolution import (
    PolicyResolution,
)
from modules.policy.domain.policy_resolution import (
    PolicyResolutionReason as Reason,
)
from modules.policy.domain.policy_resolution import (
    PolicyResolutionStatus as Status,
)
from modules.policy.domain.policy_resolver import PolicyResolver
from modules.tenancy.application.tenant_context import TenantContext
from tests.unit.policy.test_candidates import candidate, selection


def resolve(context, rows):
    return PolicyResolver().resolve(
        PolicyCandidateSet(
            context,
            tuple(rows),
            CandidateSearchStatus.FOUND if rows else CandidateSearchStatus.NO_APPLICABLE_POLICY,
        )
    )


@pytest.mark.parametrize(
    "specs,expected",
    [
        ([], None),
        ([(False, 0)], 0),
        ([(True, 1000)], 0),
        ([(False, 1000), (True, 0)], 1),
        ([(True, 10), (True, 50), (True, 100)], 2),
        ([(False, 0), (False, 1000)], 1),
        ([(True, 100), (True, 100)], "conflict"),
        ([(False, 100), (False, 100)], "conflict"),
        ([(True, 100), (True, 100), (False, 1000)], "conflict"),
        ([(True, 50), (True, 50), (True, 100)], 2),
        ([(False, 1000), (False, 1000), (True, 0)], 2),
    ],
)
def test_precedence_and_determinism(specs, expected):
    context = selection()
    rows = []
    for specific, priority in specs:
        row = candidate(context, context.portfolio_id if specific else None)
        rows.append(replace(row, policy_version=replace(row.policy_version, priority=priority)))
    for order in permutations(rows):
        result = resolve(context, order)
        assert result.context is context
        if expected is None:
            assert result.status == Status.NO_APPLICABLE_POLICY
            assert result.reason == Reason.NO_APPLICABLE_POLICY
            assert result.selected is None
        elif expected == "conflict":
            assert result.status == Status.POLICY_CONFLICT
            assert result.reason == Reason.POLICY_CONFLICT
            assert result.selected is None
        else:
            assert result.status == Status.SELECTED
            assert result.selected is rows[expected]
            assert result.selected.policy.id == rows[expected].policy.id
            assert result.selected.policy_version.id == rows[expected].policy_version.id
            assert result.selected.policy_version.terms is rows[expected].policy_version.terms
            assert result.selected.policy_version.terms.discount_limits
            assert result.selected.policy_version.terms.payment_limits
            assert result.reason is None


@pytest.mark.parametrize("reason", list(DebtIneligibilityReason))
def test_ineligible_reason_preserved(reason):
    result = PolicyResolver().resolve(
        PolicyCandidateSet(
            None,
            (),
            CandidateSearchStatus.DEBT_NOT_ELIGIBLE,
            reason,
        )
    )
    assert result.status == Status.DEBT_NOT_ELIGIBLE
    assert result.context is None and result.selected is None
    assert result.reason is reason


def test_immutability_and_private_repr():
    context = selection()
    row = candidate(context)
    original = PolicyCandidateSet(context, (row,), CandidateSearchStatus.FOUND)
    result = PolicyResolver().resolve(original)
    assert original.candidates == (row,)
    assert result.selected is row
    assert "4500" not in repr(result) and "Example" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.selected = None


@pytest.mark.parametrize(
    "status,ctx,selected,reason",
    [
        (Status.SELECTED, True, False, None),
        (Status.SELECTED, False, True, None),
        (Status.SELECTED, True, True, Reason.POLICY_CONFLICT),
        (Status.POLICY_CONFLICT, True, True, Reason.POLICY_CONFLICT),
        (Status.POLICY_CONFLICT, True, False, Reason.NO_APPLICABLE_POLICY),
        (Status.NO_APPLICABLE_POLICY, False, False, Reason.NO_APPLICABLE_POLICY),
        (Status.NO_APPLICABLE_POLICY, True, False, DebtIneligibilityReason.CLOSED_DEBT),
        (Status.DEBT_NOT_ELIGIBLE, False, True, DebtIneligibilityReason.CLOSED_DEBT),
        (Status.DEBT_NOT_ELIGIBLE, False, False, Reason.POLICY_CONFLICT),
        ("SELECTED", True, True, None),
    ],
)
def test_contradictory_results_rejected(status, ctx, selected, reason):
    context = selection()
    with pytest.raises(InvalidPolicyError):
        PolicyResolution(
            status, context if ctx else None, candidate(context) if selected else None, reason
        )


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate",
        "tenant",
        "creditor",
        "portfolio",
        "expired",
        "future",
        "criteria",
        "draft",
        "disabled",
    ],
)
def test_resolver_revalidates_even_tampered_input(kind):
    from datetime import timedelta

    from modules.policy.domain.policy_version import PolicyVersionStatus
    from modules.policy.domain.selection_criteria import SelectionCriteria

    context = selection()
    row = candidate(context, context.portfolio_id)
    original = PolicyCandidateSet(context, (row,), CandidateSearchStatus.FOUND)
    if kind == "duplicate":
        object.__setattr__(original, "candidates", (row, row))
    elif kind in ("tenant", "creditor", "portfolio"):
        object.__setattr__(context, kind + "_id", uuid4())
    elif kind == "disabled":
        object.__setattr__(row.policy, "enabled", False)
    else:
        attr, value = {
            "expired": ("effective_until", context.as_of),
            "future": ("effective_from", context.as_of + timedelta(seconds=1)),
            "criteria": ("criteria", SelectionCriteria(min_overdue_days=100)),
            "draft": ("status", PolicyVersionStatus.DRAFT),
        }[kind]
        object.__setattr__(row.policy_version, attr, value)
    with pytest.raises(InvalidPolicyError):
        PolicyResolver().resolve(original)


def test_resolver_rejects_arbitrary_list():
    with pytest.raises(InvalidPolicyError):
        PolicyResolver().resolve([])


def test_use_case_delegates_to_audited_port_and_propagates_errors():
    context, debt = TenantContext(uuid4(), 1), uuid4()
    repo = Mock()
    use_case = ResolveApplicablePolicy(repo)
    assert use_case.execute(context, debt) is repo.resolve_for_debt.return_value
    repo.resolve_for_debt.assert_called_once_with(context, debt)
    repo.resolve_for_debt.side_effect = RuntimeError("unavailable")
    with pytest.raises(RuntimeError):
        use_case.execute(context, debt)
    denial = AccessDeniedError()
    repo.resolve_for_debt.side_effect = denial
    with pytest.raises(AccessDeniedError) as error:
        use_case.execute(TenantContext(context.tenant_id), debt)
    assert error.value is denial
    repo.resolve_for_debt.assert_called_with(TenantContext(context.tenant_id), debt)
    with pytest.raises(InvalidPolicyError):
        use_case.execute(context, "uuid")
