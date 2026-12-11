from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Event

import pytest
from django.db import connection, connections, transaction

from modules.debts.infrastructure.django.models import Portfolio
from modules.debts.infrastructure.repositories.django_balance_repository import (
    DjangoBalanceRepository,
)
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.policy.domain.policy_candidate import CandidateSearchStatus as Status
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_candidate_repository import (
    DjangoPolicyCandidateRepository,
)
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.debts.test_portfolio_concurrency import wait_for_lock

from .candidate_helpers import NOW, policy, scenario, version
from .test_candidates import balance_command, find

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections and row locks required")


@pytest.mark.parametrize(
    "change", ["balance", "publication", "disable", "creditor", "portfolio", "tenant", "membership"]
)
@pytest.mark.parametrize("winner", ["matching", "writer"])
def test_matching_serializes_with_authoritative_writers(world, change, winner):
    s = scenario(world)
    root = policy(s)
    draft = version(s, root, 2, status="DRAFT", effective_from=None)
    ready, release, matching_locked = Event(), Event(), Event()
    pids = []

    def mutate():
        # Each normal writer uses Tenant-first. Parent/security mutations below
        # model the same protocol while isolating the state relevant to matching.
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=s.tenant.id)
            if change == "balance":
                DjangoBalanceRepository().apply_update(s.context, s.debt.id, balance_command())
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
            return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        if winner == "matching":
            s.repo = DjangoPolicyCandidateRepository(clock)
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
            assert result.status == Status.FOUND
            assert result.context.balance_version == 1
            assert result.context.outstanding_amount == Decimal("5500")
            assert result.candidates[0].policy_version.version == 1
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
                    assert result.candidates[0].policy_version.version == 2
    assert NegotiationPolicy.objects.filter(pk=root.pk).exists()
    assert NegotiationPolicyVersion.objects.filter(policy_id=root.pk).count() == 2


def test_matching_in_distinct_tenants_is_independent(world):
    a, b = scenario(world), scenario(world, True)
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
            assert pool.submit(worker).result(10).status == Status.FOUND
            assert find(a).status == Status.FOUND
