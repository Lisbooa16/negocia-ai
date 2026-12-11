from datetime import date, timedelta
from decimal import Decimal
from time import perf_counter
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.audit.infrastructure.django.models import AuditEvent
from modules.consumer_access.application.context import ConsumerContext
from modules.debts.domain.balance_update import BalanceUpdateCommand
from modules.debts.domain.balance_version import BalanceReason, BalanceSource
from modules.debts.domain.debt import DebtStatus
from modules.debts.domain.exceptions import DebtNotFoundError, FinancialStateUnavailableError
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion, Portfolio
from modules.debts.infrastructure.repositories.django_balance_repository import (
    DjangoBalanceRepository,
)
from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.domain.exceptions import InvalidPolicyError, PolicyStateUnavailableError
from modules.policy.domain.policy_candidate import CandidateSearchStatus as Status
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.debts.portfolio_helpers import create as create_portfolio
from tests.integration.debts.portfolio_helpers import creditor as create_creditor

from .candidate_helpers import NOW, START, policy, scenario, version

pytestmark = pytest.mark.django_db


def find(s):
    return s.repo.find_for_debt(s.context, s.debt.id)


def test_scope_and_all_overlapping_candidates_are_preserved(world):
    s, other = scenario(world), scenario(world, True)
    general = policy(s, priority=100)
    specific = policy(s, specific=True, priority=50)
    equal = policy(s, specific=True, priority=50)
    policy(s, enabled=False)
    policy(s, status="DRAFT")
    policy(other)
    wrong_creditor = policy(s)
    NegotiationPolicy.objects.filter(pk=wrong_creditor.pk).update(
        creditor_id=create_creditor(s.tenant).id
    )
    wrong_portfolio = policy(s, specific=True)
    grouping = create_portfolio(s.tenant, s.creditor, s.actor, reference="other")
    NegotiationPolicy.objects.filter(pk=wrong_portfolio.pk).update(portfolio_id=grouping.id)
    before = AuditEvent.objects.count()
    result = find(s)
    assert result.status == Status.FOUND
    assert {row.policy.id for row in result.candidates} == {general.id, specific.id, equal.id}
    assert [row.policy.id for row in result.candidates] == sorted(
        [general.id, specific.id, equal.id]
    )
    assert result.context.outstanding_amount == Decimal("5500")
    assert AuditEvent.objects.count() == before


@pytest.mark.parametrize(
    "label,allowed",
    [
        ("ma", True),
        ("oa", True),
        ("mb", False),
        ("external", False),
        ("super", False),
        ("disabled", False),
        ("inactive", False),
    ],
)
def test_authorization_revalidated_for_manually_constructed_context(world, label, allowed):
    s = scenario(world)
    policy(s)
    context = TenantContext(s.tenant.id, s.users[label].pk)
    if allowed:
        assert s.repo.find_for_debt(context, s.debt.id).status == Status.FOUND
    else:
        with pytest.raises(AccessDeniedError):
            s.repo.find_for_debt(context, s.debt.id)


def test_missing_actor_consumer_and_invalid_debt_rejected_before_queries(world):
    s = scenario(world)
    with CaptureQueriesContext(connection) as queries:
        with pytest.raises(AccessDeniedError):
            s.repo.find_for_debt(TenantContext(s.tenant.id), s.debt.id)
        with pytest.raises(InvalidTenantContextError):
            s.repo.find_for_debt(object.__new__(ConsumerContext), s.debt.id)
        with pytest.raises(InvalidPolicyError):
            s.repo.find_for_debt(s.context, "uuid")
    assert len(queries) == 0


def test_cross_tenant_and_missing_debt_are_indistinguishable(world):
    s, other = scenario(world), scenario(world, True)
    errors = []
    for debt_id in (uuid4(), other.debt.id):
        with pytest.raises(DebtNotFoundError) as error:
            s.repo.find_for_debt(s.context, debt_id)
        errors.append(str(error.value))
    assert errors[0] == errors[1]


@pytest.mark.parametrize("kind", ["tenant", "creditor", "portfolio", "settled", "cancelled"])
def test_preconditions(world, kind):
    s = scenario(world)
    policy(s)
    if kind == "tenant":
        Tenant.objects.filter(pk=s.tenant.id).update(status="SUSPENDED")
        with pytest.raises(AccessDeniedError):
            find(s)
        return
    if kind in ("creditor", "portfolio"):
        model, row = (Creditor, s.creditor) if kind == "creditor" else (Portfolio, s.portfolio)
        model.objects.filter(pk=row.id).update(status="INACTIVE")
    else:
        DjangoBalanceRepository().apply_update(s.context, s.debt.id, balance_command(kind))
    result = find(s)
    assert result.status == Status.DEBT_NOT_ELIGIBLE
    assert result.reason is not None and not result.candidates and result.context is None


def balance_command(kind="balance"):
    return BalanceUpdateCommand(
        expected_version=1,
        outstanding_amount=None
        if kind == "cancelled"
        else Decimal("0")
        if kind == "settled"
        else Decimal("4500"),
        status=DebtStatus.SETTLED
        if kind == "settled"
        else DebtStatus.CANCELLED
        if kind == "cancelled"
        else DebtStatus.OPEN,
        source=BalanceSource.MANUAL,
        external_update_reference=uuid4().hex,
        reason_code=BalanceReason.SETTLEMENT_CONFIRMED
        if kind == "settled"
        else BalanceReason.CREDITOR_CANCELLATION
        if kind == "cancelled"
        else BalanceReason.BALANCE_CORRECTION,
    )


@pytest.mark.parametrize("kind", ["missing", "amount", "version", "status"])
def test_inconsistent_latest_snapshot_is_an_error(world, kind):
    s = scenario(world)
    policy(s)
    if kind == "missing":
        DebtBalanceVersion.objects.filter(debt_id=s.debt.id).delete()
    else:
        changes = {
            "amount": {"outstanding_amount": Decimal("1")},
            "version": {"balance_version": 2},
            "status": {"status": "CANCELLED"},
        }[kind]
        Debt.objects.filter(pk=s.debt.id).update(**changes)
    with pytest.raises(FinancialStateUnavailableError):
        find(s)


def test_current_balance_changes_candidates_without_cache(world):
    s = scenario(world)
    root = policy(s, criteria=SelectionCriteria(max_outstanding_amount=Decimal("5000")))
    assert find(s).status == Status.NO_APPLICABLE_POLICY
    DjangoBalanceRepository().apply_update(s.context, s.debt.id, balance_command())
    result = find(s)
    assert result.context.balance_version == 2
    assert result.context.outstanding_amount == Decimal("4500")
    assert result.candidates[0].policy.id == root.id


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("draft", None),
        ("future", None),
        ("current", 1),
        ("expired", None),
        ("superseded", 2),
        ("no_resurrection", None),
        ("latest_draft", 1),
        ("incompatible_new", None),
        ("future_new", 1),
    ],
)
def test_publication_selection_precedes_expiry_and_matching(world, kind, expected):
    s = scenario(world)
    root = policy(
        s,
        status="DRAFT" if kind == "draft" else "PUBLISHED",
        effective_from=NOW + timedelta(days=1) if kind == "future" else START,
        effective_until=NOW if kind == "expired" else None,
    )
    if kind in ("superseded", "no_resurrection", "latest_draft", "incompatible_new", "future_new"):
        version(
            s,
            root,
            2,
            status="DRAFT" if kind == "latest_draft" else "PUBLISHED",
            effective_from=NOW + timedelta(days=1)
            if kind == "future_new"
            else NOW - timedelta(days=2),
            effective_until=NOW if kind == "no_resurrection" else None,
            criteria=SelectionCriteria(min_outstanding_amount=Decimal("6000"))
            if kind == "incompatible_new"
            else None,
        )
    # A trusted real clock is after the future publication's recorded root update.
    # Future scheduling means published_at is before effective_from.
    if kind in ("future", "future_new"):
        NegotiationPolicyVersion.objects.filter(policy=root, effective_from__gt=NOW).update(
            published_at=START + timedelta(seconds=2)
        )
        NegotiationPolicy.objects.filter(pk=root.pk).update(updated_at=START + timedelta(seconds=3))
    result = find(s)
    assert [row.policy_version.version for row in result.candidates] == (
        [] if expected is None else [expected]
    )


@pytest.mark.parametrize("seconds,days,count", [(-1, 0, 0), (0, 1, 1)])
def test_business_midnight_and_utc_effective_instant_share_one_clock(world, seconds, days, count):
    s = scenario(world)
    Debt.objects.filter(pk=s.debt.id).update(due_date=date(2026, 12, 10))
    policy(s, criteria=SelectionCriteria(min_overdue_days=1), effective_from=NOW)
    NegotiationPolicyVersion.objects.all().update(published_at=START + timedelta(seconds=1))
    NegotiationPolicy.objects.all().update(updated_at=START + timedelta(seconds=1))
    clock = Mock(return_value=NOW + timedelta(seconds=seconds))
    s.repo = DjangoPolicyCandidateRepository(clock)
    result = find(s)
    clock.assert_called_once_with()
    assert result.context.overdue_days == days
    assert len(result.candidates) == count
    assert result.context.business_date == date(2026, 12, 10 + days)


def test_future_due_date_can_match_zero_overdue(world):
    s = scenario(world)
    Debt.objects.filter(pk=s.debt.id).update(due_date=date(2026, 12, 20))
    policy(s, criteria=SelectionCriteria(max_overdue_days=0))
    assert find(s).context.overdue_days == 0
    assert find(s).status == Status.FOUND


@pytest.mark.parametrize(
    "kind", ["missing_version", "chronology", "publication_order", "root_time", "retroactive"]
)
def test_relevant_corrupt_history_fails_whole_operation(world, kind):
    s = scenario(world)
    policy(s)
    root = policy(s)
    if kind == "missing_version":
        root.versions.all().delete()
    else:
        second = version(s, root, 2, effective_from=START + timedelta(days=1))
        if kind == "chronology":
            root.versions.filter(pk=second.pk).update(created_at=START - timedelta(seconds=1))
        elif kind == "publication_order":
            root.versions.filter(pk=second.pk).update(
                effective_from=START + timedelta(microseconds=1),
                published_at=START + timedelta(microseconds=1),
                created_at=START,
            )
        elif kind == "root_time":
            NegotiationPolicy.objects.filter(pk=root.pk).update(updated_at=START)
        else:
            first = root.versions.get(version=1)
            root.versions.filter(pk=first.pk).update(
                published_at=second.published_at + timedelta(seconds=1),
                effective_from=second.effective_from + timedelta(seconds=1),
            )
    with pytest.raises(PolicyStateUnavailableError):
        find(s)


def test_query_count_constant_with_bounded_hydration_and_no_truncation(world, capsys):
    s = scenario(world)
    counts = []
    for count in (1, 10, 100):
        existing = NegotiationPolicy.objects.count()
        for _ in range(count - existing):
            root = policy(s)
            version(s, root, 2, effective_from=START + timedelta(days=1))
            version(s, root, 3, status="DRAFT", effective_from=None)
        started = perf_counter()
        with CaptureQueriesContext(connection) as queries:
            result = find(s)
        counts.append(len(queries))
        print(
            f"NEG-31 policies={count} versions={count * 3} queries={len(queries)} elapsed_ms={(perf_counter() - started) * 1000:.2f}"
        )
        assert len(result.candidates) == count
        hydration = [
            q["sql"]
            for q in queries
            if 'FROM "policy_negotiationpolicyversion"' in q["sql"]
            and '"discount_min_pct"' in q["sql"]
        ]
        assert len(hydration) == 1
        assert '"id" IN' in hydration[0]
    assert counts[0] == counts[1] == counts[2]
    output = capsys.readouterr().out
    # Included in pytest's output on explicit benchmark invocation.
    print(output)


def test_operational_limit_fails_before_history_hydration(world, monkeypatch):
    s = scenario(world)
    for _ in range(3):
        policy(s, status="DRAFT")
    monkeypatch.setattr(
        "modules.policy.infrastructure.repositories.django_policy_candidate_repository.MAX_POLICIES_PER_EVALUATION",
        2,
    )
    with CaptureQueriesContext(connection) as queries:
        with pytest.raises(PolicyStateUnavailableError, match="limit"):
            find(s)
    assert not any('"discount_min_pct"' in q["sql"] for q in queries)


@pytest.mark.parametrize("clock", [NOW.replace(tzinfo=None), "now"])
def test_invalid_trusted_clock_is_unavailability(world, clock):
    s = scenario(world)
    s.repo = DjangoPolicyCandidateRepository(lambda: clock)
    with pytest.raises(PolicyStateUnavailableError):
        find(s)
