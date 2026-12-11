from datetime import timedelta
from decimal import Decimal
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_scope
from modules.audit.infrastructure.django.models import AuditEvent
from modules.consumer_access.application.context import ConsumerContext
from modules.debts.domain.exceptions import DebtNotFoundError, FinancialStateUnavailableError
from modules.debts.infrastructure.django.models import Debt, Portfolio
from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.use_cases.resolve_applicable_policy import ResolveApplicablePolicy
from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.domain.policy_resolution import PolicyResolutionStatus as Status
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.repositories.django_policy_resolution_repository import (
    DjangoPolicyResolutionRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .candidate_helpers import NOW, apply_balance_update, policy, scenario, version
from .test_candidates import balance_command

pytestmark = pytest.mark.django_db


def repository():
    return DjangoPolicyResolutionRepository(lambda: NOW)


def resolve(s):
    return ResolveApplicablePolicy(repository()).execute(s.context, s.debt.id)


@pytest.mark.parametrize("mode", ["selected", "absent", "conflict", "ineligible"])
def test_mandatory_audit_exactly_once_and_correlation(world, mode):
    s = scenario(world)
    if mode in ("selected", "conflict"):
        root = policy(s)
    if mode == "conflict":
        policy(s)
    if mode == "ineligible":
        Creditor.objects.filter(pk=s.creditor.id).update(status="INACTIVE")
    before = AuditEvent.objects.count()
    cid = uuid4()
    with correlation_scope(cid):
        result = resolve(s)
    assert AuditEvent.objects.count() == before + 1
    event = AuditEvent.objects.get(action="policy.resolve")
    assert event.correlation_id == cid
    assert event.actor_id == s.actor.pk and event.actor_verified
    assert event.tenant_id == s.tenant.id
    assert event.metadata == {"source": "INTERNAL"}
    if mode == "selected":
        assert result.status == Status.SELECTED
        assert result.selected.policy.id == root.id
        assert event.target_type == "POLICY_VERSION"
        assert event.target_id == result.selected.policy_version.id
        assert event.outcome == "SUCCESS" and event.reason_code is None
    else:
        expected = {
            "absent": Status.NO_APPLICABLE_POLICY,
            "conflict": Status.POLICY_CONFLICT,
            "ineligible": Status.DEBT_NOT_ELIGIBLE,
        }[mode]
        assert result.status == expected and result.selected is None
        assert event.outcome == "DENIED" and event.reason_code == expected.value
        assert event.target_type == "DEBT" and event.target_id == s.debt.id


@pytest.mark.parametrize("mode", ["selected", "absent", "conflict", "ineligible"])
@pytest.mark.parametrize("failure", ["writer", "insert"])
def test_audit_failure_never_releases_resolution(world, mode, failure):
    s = scenario(world)
    if mode != "absent":
        policy(s)
    if mode == "conflict":
        policy(s)
    if mode == "ineligible":
        Creditor.objects.filter(pk=s.creditor.id).update(status="INACTIVE")
    baseline = list(Debt.objects.values())
    path = (
        "modules.audit.infrastructure.service.DjangoAuditWriter.append"
        if failure == "writer"
        else "modules.audit.infrastructure.django.models.AuditEvent.objects.create"
    )
    from django.db import DatabaseError

    error = AuditUnavailableError() if failure == "writer" else DatabaseError()
    with patch(path, side_effect=error):
        with pytest.raises(AuditUnavailableError):
            resolve(s)
    assert not AuditEvent.objects.filter(action="policy.resolve").exists()
    assert list(Debt.objects.values()) == baseline
    assert resolve(s).status is not None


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
def test_authority_is_reloaded(world, label, allowed):
    s = scenario(world)
    policy(s)
    s.context = TenantContext(s.tenant.id, s.users[label].pk)
    if allowed:
        assert resolve(s).status == Status.SELECTED
    else:
        with pytest.raises(AccessDeniedError):
            resolve(s)
        assert not AuditEvent.objects.filter(action="policy.resolve").exists()


def test_invalid_authority_and_missing_or_external_debt(world):
    s, other = scenario(world), scenario(world, True)
    repo = repository()
    with pytest.raises(AccessDeniedError):
        repo.resolve_for_debt(TenantContext(s.tenant.id), s.debt.id)
    with pytest.raises(InvalidTenantContextError):
        repo.resolve_for_debt(object.__new__(ConsumerContext), s.debt.id)
    for debt_id in (uuid4(), other.debt.id):
        with pytest.raises(DebtNotFoundError):
            repo.resolve_for_debt(s.context, debt_id)
    assert not AuditEvent.objects.filter(action="policy.resolve").exists()
    Tenant.objects.filter(pk=s.tenant.id).update(status="SUSPENDED")
    with pytest.raises(AccessDeniedError):
        resolve(s)


@pytest.mark.parametrize("kind", ["portfolio", "creditor", "closed"])
def test_ineligibility_preserves_reason(world, kind):
    s = scenario(world)
    policy(s)
    if kind == "portfolio":
        Portfolio.objects.filter(pk=s.portfolio.id).update(status="INACTIVE")
    elif kind == "creditor":
        Creditor.objects.filter(pk=s.creditor.id).update(status="INACTIVE")
    else:
        apply_balance_update(s, balance_command("settled"))
    result = resolve(s)
    assert result.status == Status.DEBT_NOT_ELIGIBLE
    assert (
        result.reason.value
        == {
            "portfolio": "INACTIVE_PORTFOLIO",
            "creditor": "INACTIVE_CREDITOR",
            "closed": "CLOSED_DEBT",
            "zero": "NON_POSITIVE_BALANCE",
            "currency": "UNSUPPORTED_CURRENCY",
        }[kind]
    )


@pytest.mark.parametrize(
    "specific,priority,conflict", [(True, 0, False), (False, 999, False), (True, 1000, True)]
)
def test_scope_priority_and_conflict_from_persistence(world, specific, priority, conflict):
    s = scenario(world)
    policy(s, priority=500)
    root = policy(s, specific=specific, priority=priority)
    if conflict:
        policy(s, specific=specific, priority=priority)
    result = resolve(s)
    if conflict:
        assert result.status == Status.POLICY_CONFLICT
    else:
        assert result.selected.policy.id == root.id


def test_expiry_and_latest_publication_never_resurrect_old_terms(world):
    s = scenario(world)
    fallback = policy(s, priority=0)
    root = policy(s, specific=True, effective_until=NOW - timedelta(days=1))
    assert resolve(s).selected.policy.id == fallback.id
    version(
        s,
        root,
        2,
        effective_from=NOW - timedelta(hours=1),
        criteria=SelectionCriteria(min_overdue_days=9999),
    )
    assert resolve(s).selected.policy.id == fallback.id


def test_balance_publication_disable_are_reloaded(world):
    from modules.policy.infrastructure.django.models import NegotiationPolicy
    from modules.policy.infrastructure.repositories.django_policy_repository import (
        DjangoPolicyRepository,
    )

    s = scenario(world)
    root = policy(s, criteria=SelectionCriteria(min_outstanding_amount=Decimal("5000")))
    assert resolve(s).selected.policy.id == root.id
    apply_balance_update(s, balance_command())
    assert resolve(s).status == Status.NO_APPLICABLE_POLICY
    draft = version(s, root, 2, status="DRAFT", effective_from=None)
    DjangoPolicyRepository(lambda: NOW - timedelta(seconds=1)).publish_version(
        s.context, root.id, draft.id
    )
    result = resolve(s)
    assert result.selected.policy_version.id == draft.id and result.context.balance_version == 2
    NegotiationPolicy.objects.filter(pk=root.id).update(enabled=False)
    assert resolve(s).status == Status.NO_APPLICABLE_POLICY


@pytest.mark.parametrize("failure", ["financial", "query", "history"])
def test_technical_failure_is_not_a_business_result(world, failure):
    s = scenario(world)
    policy(s)
    if failure == "financial":
        Debt.objects.filter(pk=s.debt.id).update(balance_version=2)
        error, path = FinancialStateUnavailableError, None
    else:
        path = "modules.policy.infrastructure.repositories.django_policy_candidate_repository." + (
            "validate_histories" if failure == "history" else "scope"
        )
        error = PolicyStateUnavailableError
    if path:
        with patch(path, side_effect=error()):
            with pytest.raises(error):
                resolve(s)
    else:
        with pytest.raises(error):
            resolve(s)
    event = AuditEvent.objects.get(action="policy.resolve")
    assert event.outcome == "FAILURE" and event.reason_code == "PERSISTENCE_FAILURE"
    assert event.actor_id is None and event.tenant_id is None
    assert event.target_id is None and event.target_type is None


@pytest.mark.django_db(transaction=True)
def test_outer_rollback_removes_uncommitted_event(world):
    s = scenario(world)
    policy(s)
    with pytest.raises(RuntimeError), transaction.atomic():
        assert resolve(s).status == Status.SELECTED
        assert AuditEvent.objects.filter(action="policy.resolve").count() == 1
        raise RuntimeError("caller rollback")
    assert not AuditEvent.objects.filter(action="policy.resolve").exists()
    assert resolve(s).status == Status.SELECTED


def test_query_count_is_constant_and_measure_real_latency(world):
    measurements = []
    s = scenario(world)
    previous = 0
    for count in (1, 10, 100):
        for number in range(previous, count):
            root = policy(s, priority=number)
            version(s, root, 2, status="DRAFT", effective_from=None)
            version(s, root, 3, status="DRAFT", effective_from=None)
        previous = count
        start = perf_counter()
        with CaptureQueriesContext(connection) as queries:
            result = resolve(s)
        elapsed = (perf_counter() - start) * 1000
        assert result.status == Status.SELECTED
        measurements.append((count, count * 3, len(queries), round(elapsed, 2)))
    assert len({row[2] for row in measurements}) == 1
    print("NEG-32 benchmark (policies, versions, queries, ms):", measurements)


@pytest.mark.django_db(transaction=True)
def test_commit_failure_never_releases_resolution(world):
    from django.db import DatabaseError

    s = scenario(world)
    policy(s)
    with patch.object(connection, "commit", side_effect=DatabaseError("commit unavailable")):
        with pytest.raises(DatabaseError, match="commit unavailable"):
            resolve(s)
    assert not AuditEvent.objects.filter(action="policy.resolve", outcome="SUCCESS").exists()
    assert resolve(s).status == Status.SELECTED


def test_secondary_audit_error_does_not_mask_original(world):
    s = scenario(world)
    policy(s)
    original = AuditUnavailableError("mandatory audit failed")
    with patch(
        "modules.policy.infrastructure.repositories.django_policy_resolution_repository.record",
        side_effect=[original, RuntimeError("secondary audit failed")],
    ):
        with pytest.raises(AuditUnavailableError) as error:
            resolve(s)
    assert error.value is original
    assert not AuditEvent.objects.filter(action="policy.resolve").exists()


def test_resolution_captures_business_clock_once(world):
    from unittest.mock import Mock

    s = scenario(world)
    policy(s)
    clock = Mock(return_value=NOW)
    result = DjangoPolicyResolutionRepository(clock).resolve_for_debt(s.context, s.debt.id)
    assert result.context.as_of == NOW
    clock.assert_called_once_with()
