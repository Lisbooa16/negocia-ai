from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.exceptions import BalanceConflictError
from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.infrastructure.django.models import Tenant

from .balance_helpers import update
from .financial_helpers import create_debt, setup
from .test_portfolio_concurrency import wait_for_lock

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections required")


@pytest.mark.parametrize(
    "mode", ["different_keys", "replay", "conflicting_intent", "settlement", "cancellation"]
)
@pytest.mark.parametrize("reverse", [False, True])
def test_serialized_updates_with_lock_evidence(world, mode, reverse):
    a, _, users = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    first = {}
    second = {
        "different_keys": dict(external_update_reference="other"),
        "replay": {},
        "conflicting_intent": dict(outstanding_amount="4400"),
        "settlement": dict(
            external_update_reference="settle",
            status="SETTLED",
            outstanding_amount="0",
            reason_code="SETTLEMENT_CONFIRMED",
        ),
        "cancellation": dict(
            external_update_reference="cancel",
            status="CANCELLED",
            outstanding_amount=None,
            reason_code="INVALID_DEBT",
        ),
    }[mode]
    if reverse:
        first, second = second, first
    ready, pids = Event(), []

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                return update(a, users["ma"], debt, **second)
            except BalanceConflictError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            winner = update(a, users["ma"], debt, **first)
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
        loser = future.result(20)
    if mode == "replay":
        assert loser.replayed and loser.snapshot == winner.snapshot
    else:
        assert loser == (
            "idempotency_conflict" if mode == "conflicting_intent" else "version_conflict"
        )
    assert Debt.objects.get(pk=debt.id).balance_version == 2
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 2
    events = AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS")
    assert events.count() == 1 and events.get().target_id == debt.id


@pytest.mark.parametrize("change", ["suspension", "revocation", "demotion"])
@pytest.mark.parametrize("winner", ["change", "update"])
def test_authorization_commit_orders(world, change, winner):
    a, _, users = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    ready, pids = Event(), []

    def modify():
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if change == "suspension":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            else:
                Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(
                    **({"status": "INACTIVE"} if change == "revocation" else {"role": "OPERATOR"})
                )

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return update(a, users["ma"], debt) if winner == "change" else modify()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if winner == "update":
                update(a, users["ma"], debt)
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
            if winner == "change":
                modify()
        if winner == "change":
            with pytest.raises(AccessDeniedError):
                future.result(20)
        else:
            future.result(20)
    expected = 1 if winner == "update" else 0
    assert Debt.objects.get(pk=debt.id).balance_version == 1 + expected
    assert DebtBalanceVersion.objects.filter(debt_id=debt.id).count() == 1 + expected
    events = AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS")
    assert events.count() == expected
    assert set(events.values_list("target_id", flat=True)) == ({debt.id} if expected else set())


def test_distinct_tenants_do_not_block(world):
    a, b, users = world
    ra, rb = setup(a), setup(b)
    da, db = create_debt(a, ra[3], ra[2]), create_debt(b, rb[3], rb[2])
    barrier = Barrier(2)

    def worker():
        try:
            barrier.wait(10)
            return update(b, users["mb"], db)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            update(a, users["ma"], da)
            future = pool.submit(worker)
            barrier.wait(10)
            # Must commit tenant B while tenant A's transaction remains open.
            assert not future.result(10).replayed
    events = AuditEvent.objects.filter(action="debt.balance.update", outcome="SUCCESS")
    assert events.count() == 2
    assert set(events.values_list("target_id", flat=True)) == {da.id, db.id}
