from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.use_cases.find_applicable_policies import FindApplicablePolicies
from modules.policy.domain.exceptions import InvalidPolicyError, PolicyStateUnavailableError
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_candidate import (
    CandidateSearchStatus as Status,
)
from modules.policy.domain.policy_candidate import (
    DebtIneligibilityReason,
    PolicyCandidate,
    PolicyCandidateSet,
    PolicyScope,
)
from modules.policy.domain.policy_matching import match_policy
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from modules.policy.domain.selection_context import PolicySelectionContext, calculate_overdue_days
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.shared.domain.currency import Currency
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError, TenantContextRequiredError
from tests.unit.policy.helpers import terms

NOW = datetime(2026, 12, 11, 3, tzinfo=UTC)


def selection():
    return PolicySelectionContext(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        Decimal("4500.00"),
        Currency.BRL,
        3,
        date(2026, 12, 1),
        date(2026, 12, 11),
        NOW,
    )


def candidate(context, portfolio=None):
    policy = NegotiationPolicy(
        uuid4(),
        context.tenant_id,
        context.creditor_id,
        portfolio,
        "example",
        "Example",
        True,
        NOW - timedelta(days=20),
        NOW - timedelta(days=10),
    )
    version = NegotiationPolicyVersion(
        uuid4(),
        policy.tenant_id,
        policy.id,
        1,
        PolicyVersionStatus.PUBLISHED,
        terms(),
        SelectionCriteria(),
        100,
        NOW - timedelta(days=10),
        None,
        1,
        policy.created_at,
        NOW - timedelta(days=10),
    )
    return PolicyCandidate(
        policy, version, PolicyScope.PORTFOLIO if portfolio else PolicyScope.CREDITOR
    )


@pytest.mark.parametrize("day,expected", [(1, 10), (10, 1), (11, 0), (20, 0)])
def test_calendar_overdue(day, expected):
    assert (
        calculate_overdue_days(due_date=date(2026, 12, day), business_date=date(2026, 12, 11))
        == expected
    )


@pytest.mark.parametrize("days,expected", [(29, False), (30, True), (90, True), (91, False)])
@pytest.mark.parametrize(
    "money,within", [("999.99", False), ("1000", True), ("5000", True), ("5000.01", False)]
)
def test_inclusive_matching(days, expected, money, within):
    criteria = SelectionCriteria(30, 90, Decimal("1000"), Decimal("5000"))
    assert criteria.matches(overdue_days=days, outstanding_amount=Decimal(money)) == (
        expected and within
    )


def test_unbounded_and_single_bounds():
    for criteria in (
        SelectionCriteria(),
        SelectionCriteria(min_overdue_days=10),
        SelectionCriteria(max_overdue_days=10),
        SelectionCriteria(min_outstanding_amount=Decimal("4500")),
        SelectionCriteria(max_outstanding_amount=Decimal("4500")),
    ):
        assert criteria.matches(overdue_days=10, outstanding_amount=Decimal("4500"))


@pytest.mark.parametrize(
    "days,money",
    [
        (-1, Decimal(1)),
        (True, Decimal(1)),
        (1.0, Decimal(1)),
        (1, 1.0),
        (1, Decimal("NaN")),
        (1, Decimal("Infinity")),
        (1, Decimal(0)),
        (1, Decimal(-1)),
    ],
)
def test_matching_rejects_invalid_input(days, money):
    with pytest.raises(InvalidPolicyError):
        SelectionCriteria().matches(overdue_days=days, outstanding_amount=money)


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": "uuid"},
        {"debt_id": None},
        {"creditor_id": 1},
        {"portfolio_id": "uuid"},
        {"outstanding_amount": Decimal(0)},
        {"outstanding_amount": Decimal("NaN")},
        {"outstanding_amount": Decimal("Infinity")},
        {"outstanding_amount": 1.0},
        {"currency": "BRL"},
        {"balance_version": 0},
        {"balance_version": True},
        {"due_date": NOW},
        {"business_date": NOW},
        {"as_of": NOW.replace(tzinfo=None)},
        {"as_of": NOW.astimezone(timezone(timedelta(hours=-3)))},
    ],
)
def test_selection_validation(changes):
    with pytest.raises(InvalidPolicyError):
        replace(selection(), **changes)


def test_selection_immutable_private_and_derived():
    context = selection()
    assert context.overdue_days == 10
    assert "outstanding_amount" not in repr(context)
    assert str(context.outstanding_amount) not in repr(context)
    assert repr(context.outstanding_amount) not in repr(context)
    assert replace(context, balance_version=2**40).balance_version == 2**40
    with pytest.raises(FrozenInstanceError):
        context.balance_version = 4


@pytest.mark.parametrize("identity_field", ["tenant_id", "debt_id", "creditor_id", "portfolio_id"])
def test_selection_private_repr_with_amount_like_uuid(identity_field):
    context = replace(selection(), **{identity_field: UUID("00000000-0000-4000-8000-3f1f7ad4500a")})
    assert "4500" in repr(context)
    assert "outstanding_amount" not in repr(context)
    assert str(context.outstanding_amount) not in repr(context)
    assert repr(context.outstanding_amount) not in repr(context)


def test_candidate_collection_keeps_general_specific_and_equal_priorities():
    context = selection()
    general, specific = candidate(context), candidate(context, context.portfolio_id)
    result = PolicyCandidateSet(context, (general, specific), Status.FOUND)
    assert len(result.candidates) == 2
    with pytest.raises(FrozenInstanceError):
        result.candidates = ()


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate",
        "tenant",
        "creditor",
        "portfolio",
        "empty_found",
        "nonempty_absent",
        "mutable",
        "expired",
        "future",
        "criteria",
    ],
)
def test_result_rejects_inconsistent_candidates(kind):
    context = selection()
    row = candidate(context)
    rows, status = (row,), Status.FOUND
    if kind == "duplicate":
        rows = (row, row)
    elif kind in ("tenant", "creditor", "portfolio"):
        context = replace(context, **{kind + "_id": uuid4()})
        if kind == "portfolio":
            row = candidate(selection(), uuid4())
            rows = (row,)
    elif kind == "empty_found":
        rows = ()
    elif kind == "nonempty_absent":
        status = Status.NO_APPLICABLE_POLICY
    elif kind == "mutable":
        rows = [row]
    else:
        updates = {
            "expired": {"effective_until": NOW},
            "future": {"effective_from": NOW + timedelta(seconds=1)},
            "criteria": {"criteria": SelectionCriteria(min_overdue_days=11)},
        }
        rows = (replace(row, policy_version=replace(row.policy_version, **updates[kind])),)
    with pytest.raises(InvalidPolicyError):
        PolicyCandidateSet(context, rows, status)


def test_candidate_scope_and_aggregate_validation():
    row = candidate(selection())
    for changes in (
        {"scope": PolicyScope.PORTFOLIO},
        {"scope": "CREDITOR"},
        {"policy": replace(row.policy, enabled=False)},
        {"policy_version": replace(row.policy_version, policy_id=uuid4())},
        {
            "policy_version": replace(
                row.policy_version, status=PolicyVersionStatus.DRAFT, published_at=None
            )
        },
    ):
        with pytest.raises(InvalidPolicyError):
            replace(row, **changes)


def test_ineligible_and_absent_are_distinct():
    assert PolicyCandidateSet(selection(), (), Status.NO_APPLICABLE_POLICY).reason is None
    assert (
        PolicyCandidateSet(
            None, (), Status.DEBT_NOT_ELIGIBLE, DebtIneligibilityReason.CLOSED_DEBT
        ).context
        is None
    )
    with pytest.raises(InvalidPolicyError):
        PolicyCandidateSet(None, (), Status.DEBT_NOT_ELIGIBLE)


def test_pure_matching_excludes_expired_future_and_nonmatching_version():
    context = selection()
    row = candidate(context)
    assert match_policy(row.policy, row.policy_version, context) == row
    for changes in (
        {"effective_until": NOW},
        {"effective_from": NOW + timedelta(seconds=1)},
        {"criteria": SelectionCriteria(min_outstanding_amount=Decimal("5000"))},
    ):
        assert match_policy(row.policy, replace(row.policy_version, **changes), context) is None


def test_use_case_delegates_once_without_resolving():
    context, debt_id = TenantContext(uuid4(), 1), uuid4()
    expected = PolicyCandidateSet(selection(), (), Status.NO_APPLICABLE_POLICY)
    repo = Mock(find_for_debt=Mock(return_value=expected))
    assert FindApplicablePolicies(repo).execute(context=context, debt_id=debt_id) is expected
    repo.find_for_debt.assert_called_once_with(context, debt_id)
    repo.find_for_debt.side_effect = PolicyStateUnavailableError()
    with pytest.raises(PolicyStateUnavailableError):
        FindApplicablePolicies(repo).execute(context, debt_id)


@pytest.mark.parametrize(
    "context,error",
    [
        (None, TenantContextRequiredError),
        (object(), InvalidTenantContextError),
        (TenantContext(uuid4()), AccessDeniedError),
    ],
)
def test_use_case_rejects_invalid_authority(context, error):
    repo = Mock()
    with pytest.raises(error):
        FindApplicablePolicies(repo).execute(context, uuid4())
    repo.find_for_debt.assert_not_called()


def test_use_case_rejects_invalid_debt_id():
    with pytest.raises(InvalidPolicyError):
        FindApplicablePolicies(Mock()).execute(TenantContext(uuid4(), 1), "uuid")
