from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.application.use_cases.resolve_authenticated_context import (
    ResolveAuthenticatedContext,
)
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership, User
from modules.policy.domain.exceptions import DuplicatePolicyError, PolicyRelationshipError
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.debts.test_portfolio_concurrency import wait_for_lock

from .helpers import create, creditor, portfolio

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections and lock evidence required")


def assert_records(expected):
    ids = set(NegotiationPolicy.objects.values_list("id", flat=True))
    assert len(ids) == expected
    assert NegotiationPolicyVersion.objects.count() == expected
    assert set(NegotiationPolicyVersion.objects.values_list("policy_id", flat=True)) == ids
    events = AuditEvent.objects.filter(action="policy.create", outcome="SUCCESS")
    assert events.count() == expected and set(events.values_list("target_id", flat=True)) == ids


@pytest.mark.parametrize("mode", ["same_creditor", "different_creditors", "different_tenants"])
def test_unique_reference_races(world, mode):
    a, b, users = world
    first = creditor(a)
    tenant2 = b if mode == "different_tenants" else a
    actor2 = users["mb"] if mode == "different_tenants" else users["ma"]
    second = first if mode == "same_creditor" else creditor(tenant2)
    barrier = Barrier(2)

    def run(tenant, user, parent):
        try:
            barrier.wait(10)
            create(tenant, user, parent)
            return "success"
        except DuplicatePolicyError:
            return "duplicate"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(run, a, users["ma"], first),
            pool.submit(run, tenant2, actor2, second),
        ]
        results = sorted(f.result(20) for f in futures)
    assert results == (
        ["duplicate", "success"] if mode == "same_creditor" else ["success", "success"]
    )
    assert_records(1 if mode == "same_creditor" else 2)


@pytest.mark.parametrize("change", ["creditor", "portfolio", "tenant", "revoke", "demote", "user"])
@pytest.mark.parametrize("winner", ["change", "policy"])
def test_active_chain_and_authorization_commit_orders(world, monkeypatch, change, winner):
    a, _, users = world
    user = users["ma"]
    parent = creditor(a)
    grouping = portfolio(a, parent)
    ready, preliminary = Event(), Event()
    pids = []
    original = ResolveAuthenticatedContext.execute

    def resolve(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        preliminary.set()
        return result

    monkeypatch.setattr(ResolveAuthenticatedContext, "execute", resolve)

    def mutate():
        # Same global locks as production status/membership writers.
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if change in ("revoke", "demote", "user"):
                User.objects.select_for_update().get(pk=user.pk)
                list(Membership.objects.select_for_update().filter(user=user, tenant_id=a.id))
            if change in ("creditor", "portfolio"):
                Creditor.objects.select_for_update().get(pk=parent.id)
            if change == "portfolio":
                Portfolio.objects.select_for_update().get(pk=grouping.id)
            if change == "creditor":
                Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")
            elif change == "portfolio":
                Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")
            elif change == "tenant":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            elif change == "revoke":
                Membership.objects.filter(user=user, tenant_id=a.id).update(status="INACTIVE")
            elif change == "demote":
                Membership.objects.filter(user=user, tenant_id=a.id).update(role="OPERATOR")
            else:
                User.objects.filter(pk=user.pk).update(is_active=False)

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return create(a, user, parent, grouping) if winner == "change" else mutate()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if winner == "change":
                Tenant.objects.select_for_update().get(pk=a.id)
            else:
                create(a, user, parent, grouping)
            preliminary.clear()
            future = pool.submit(worker)
            assert ready.wait(10)
            if winner == "change":
                assert preliminary.wait(10)
            wait_for_lock(pids[0])
            if winner == "change":
                mutate()
        if winner == "change":
            with pytest.raises(
                PolicyRelationshipError
                if change in ("creditor", "portfolio")
                else AccessDeniedError
            ):
                future.result(15)
        else:
            future.result(15)
    assert_records(1 if winner == "policy" else 0)
