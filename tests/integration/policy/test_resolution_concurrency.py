from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Event
from uuid import uuid4

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.correlation import correlation_scope
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.policy.domain.policy_resolution import PolicyResolutionStatus as Status
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.policy.infrastructure.repositories.django_policy_resolution_repository import (
    DjangoPolicyResolutionRepository,
)
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.debts.test_portfolio_concurrency import wait_for_lock

from .candidate_helpers import NOW, apply_balance_update, policy, scenario, version
from .test_candidates import balance_command


def find(s):
    return s.repo.resolve_for_debt(s.context, s.debt.id)


pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections and row locks required")


@pytest.mark.parametrize(
    "change", ["balance", "publication", "disable", "creditor", "portfolio", "tenant", "membership"]
)
@pytest.mark.parametrize("winner", ["matching", "writer"])
def test_resolution_serializes_with_authoritative_writers(world, change, winner):
    s = scenario(world)
    s.repo = DjangoPolicyResolutionRepository(lambda: NOW)
    root = policy(s)
    draft = version(s, root, 2, status="DRAFT", effective_from=None)
    ready, release, matching_locked = Event(), Event(), Event()
    pids = []
    cid = uuid4()

    def mutate():
        # Each normal writer uses Tenant-first. Parent/security mutations below
        # model the same protocol while isolating the state relevant to matching.
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=s.tenant.id)
            if change == "balance":
                apply_balance_update(s, balance_command())
            elif change == "publication":
                DjangoPolicyRepository(lambda: NOW - timedelta(seconds=1)).publish_version(
                    s.context, root.id, draft.id
                )
            elif change == "disable":
                DjangoPolicyRepository(lambda: NOW).change_status(s.context, root.id, False)
            elif change == "creditor":
                Creditor.objects.filter(pk=s.creditor.id).update(status="INACTIVE")
            elif change == "portfolio":
                Portfolio.objects.filter(pk=s.portfolio.id).update(status="INACTIVE")
            elif change == "tenant":
                Tenant.objects.filter(pk=s.tenant.id).update(status="SUSPENDED")
            else:
                Membership.objects.filter(tenant_id=s.tenant.id, user_id=s.actor.pk).update(
                    status="INACTIVE"
                )

    def clock():
        # Called after financial reads and after authorization locks. While held,
        # an independent writer must be observably blocked by PostgreSQL.
        matching_locked.set()
        assert release.wait(15)
        return NOW

    def worker(operation):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            with correlation_scope(cid):
                return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        if winner == "matching":
            s.repo = DjangoPolicyResolutionRepository(clock)
            matching = pool.submit(worker, lambda: find(s))
            assert matching_locked.wait(10)
            ready.clear()
            writer = pool.submit(worker, mutate)
            assert ready.wait(10)
            try:
                wait_for_lock(pids[-1])
            finally:
                release.set()
            result = matching.result(15)
            writer.result(15)
            assert result.status == Status.SELECTED
            assert result.context.balance_version == 1
            assert result.context.outstanding_amount == Decimal("5500")
            assert result.selected.policy_version.version == 1
        else:
            with transaction.atomic():
                Tenant.objects.select_for_update().get(pk=s.tenant.id)
                matching = pool.submit(worker, lambda: find(s))
                assert ready.wait(10)
                wait_for_lock(pids[0])
                mutate()
            if change in ("tenant", "membership"):
                with pytest.raises(AccessDeniedError):
                    matching.result(15)
                event = AuditEvent.objects.get(action="access.denied")
                assert event.reason_code == "MEMBERSHIP_DENIED"
                assert event.correlation_id == cid
                assert event.actor_id is None and not event.actor_verified
                assert event.tenant_id is None and event.target_id is None
                assert event.target_type is None
                assert not AuditEvent.objects.filter(action="policy.resolve").exists()
            else:
                result = matching.result(15)
                if change in ("creditor", "portfolio"):
                    assert result.status == Status.DEBT_NOT_ELIGIBLE
                elif change == "disable":
                    assert result.status == Status.NO_APPLICABLE_POLICY
                elif change == "balance":
                    assert result.context.balance_version == 2
                    assert result.context.outstanding_amount == Decimal("4500")
                else:
                    assert result.selected.policy_version.version == 2
    assert NegotiationPolicy.objects.filter(pk=root.pk).exists()
    assert NegotiationPolicyVersion.objects.filter(policy_id=root.pk).count() == 2


def test_resolution_in_distinct_tenants_is_independent(world):
    a, b = scenario(world), scenario(world, True)
    a.repo = DjangoPolicyResolutionRepository(lambda: NOW)
    b.repo = DjangoPolicyResolutionRepository(lambda: NOW)
    policy(a)
    policy(b)

    def worker():
        try:
            return find(b)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.tenant.id)
            assert pool.submit(worker).result(10).status == Status.SELECTED
            assert find(a).status == Status.SELECTED


@pytest.mark.parametrize("change", ["publication", "balance"])
@pytest.mark.parametrize("audit_fails", [False, True])
def test_writer_blocks_after_selection_until_mandatory_audit_finishes(world, change, audit_fails):
    from unittest.mock import patch

    from modules.audit.domain.exceptions import AuditUnavailableError
    from modules.audit.infrastructure.django.models import AuditEvent
    from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
    from modules.policy.domain.policy_resolver import PolicyResolver

    s = scenario(world)
    s.repo = DjangoPolicyResolutionRepository(lambda: NOW)
    root = policy(s)
    draft = version(s, root, 2, status="DRAFT", effective_from=None)
    selected, release, writer_ready = Event(), Event(), Event()
    pids, snapshots = [], []
    pure_resolve = PolicyResolver.resolve

    def pause_after_selection(self, candidates):
        result = pure_resolve(self, candidates)
        snapshots.append(result)
        selected.set()
        assert release.wait(15)
        return result

    def writer():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            writer_ready.set()
            if change == "publication":
                DjangoPolicyRepository(lambda: NOW - timedelta(seconds=1)).publish_version(
                    s.context, root.id, draft.id
                )
            else:
                apply_balance_update(s, balance_command())
        finally:
            connections.close_all()

    def reader():
        try:
            return find(s)
        finally:
            connections.close_all()

    append = DjangoAuditWriter.append

    def audit(self, event):
        if event.action == "policy.resolve" and audit_fails:
            raise AuditUnavailableError()
        return append(self, event)

    with (
        patch.object(PolicyResolver, "resolve", pause_after_selection),
        patch.object(DjangoAuditWriter, "append", audit),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        resolving = pool.submit(reader)
        assert selected.wait(10)
        writing = pool.submit(writer)
        assert writer_ready.wait(10)
        try:
            wait_for_lock(pids[0])
            assert not writing.done()
            assert not AuditEvent.objects.filter(action="policy.resolve").exists()
        finally:
            release.set()
        if audit_fails:
            with pytest.raises(AuditUnavailableError):
                resolving.result(15)
        else:
            result = resolving.result(15)
            event = AuditEvent.objects.get(action="policy.resolve")
            assert event.target_id == result.selected.policy_version.id
            assert result.selected.policy_version.version == 1
            assert result.context.balance_version == 1
        writing.result(15)
    assert AuditEvent.objects.filter(action="policy.resolve").count() == (0 if audit_fails else 1)
    # Both successful commit and failed audit release the Tenant lock safely.
    retried = find(s)
    assert retried.status == Status.SELECTED
    if change == "publication":
        assert retried.selected.policy_version.id == draft.id
    else:
        assert retried.context.balance_version == 2
