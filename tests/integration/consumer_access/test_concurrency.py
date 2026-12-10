from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.django.models import ConsumerGrant, ConsumerSession
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.tenancy.infrastructure.django.models import Tenant

from .conftest import SyntheticAuthority, debt, issue

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires real independent PostgreSQL connections and lock evidence")


def wait_for_lock(pid):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", [pid])
            row = cursor.fetchone()
        if row and row[0] == "Lock":
            return
        sleep(0.02)
    raise AssertionError("Worker did not wait on a PostgreSQL lock")


def locked_race(tenant, first, second):
    ready, pids = Event(), []

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                return second()
            except ConsumerAccessError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=tenant.id)
            result = first()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
        return result, future.result(20)


def test_double_exchange_one_commit(world):
    a, _, a1, *_ = world
    _, token = issue(a, a1)
    store = DjangoConsumerAccessStore()
    first, second = locked_race(a, lambda: store.exchange(token), lambda: store.exchange(token))
    assert isinstance(first, tuple) and second == "invalid_credentials"
    assert ConsumerSession.objects.count() == 1
    assert ConsumerGrant.objects.get().status == "CONSUMED"
    assert (
        AuditEvent.objects.filter(action="consumer.grant.consume", outcome="SUCCESS").count() == 1
    )


@pytest.mark.parametrize("change", ["grant", "verification", "tenant"])
@pytest.mark.parametrize("winner", ["exchange", "change"])
def test_exchange_against_revocation_or_suspension(world, change, winner):
    a, _, a1, *_ = world
    grant_id, token = issue(a, a1)
    store = DjangoConsumerAccessStore(SyntheticAuthority())
    grant = ConsumerGrant.objects.get(id=grant_id)

    def modify():
        if change == "tenant":
            Tenant.objects.filter(id=a.id).update(status="SUSPENDED")
        else:
            store.revoke(a.id, grant.id if change == "grant" else grant.verification_id, change)

    def exchange():
        return store.exchange(token)

    first, second = locked_race(
        a,
        exchange if winner == "exchange" else modify,
        modify if winner == "exchange" else exchange,
    )
    successes = AuditEvent.objects.filter(
        action="consumer.grant.consume", outcome="SUCCESS"
    ).count()
    assert successes == ConsumerSession.objects.count() == (1 if winner == "exchange" else 0)
    if winner == "change":
        assert second == "invalid_credentials"
    else:
        with pytest.raises(ConsumerAccessError):
            store.resolve(first[0])


@pytest.mark.parametrize("winner", ["logout", "read"])
def test_logout_against_financial_request(world, winner):
    a, _, a1, *_ = world
    row = debt(a, a1)
    _, token = issue(a, a1)
    store = DjangoConsumerAccessStore()
    credential, _ = store.exchange(token)
    context = store.resolve(credential)

    def read():
        return DjangoConsumerDebtReader().get_by_id(context, row.id)

    def logout():
        return store.logout(credential)

    first, second = locked_race(
        a, logout if winner == "logout" else read, read if winner == "logout" else logout
    )
    assert ConsumerSession.objects.get().revoked_at is not None
    assert AuditEvent.objects.filter(action="consumer.debt.read", outcome="SUCCESS").count() == (
        1 if winner == "read" else 0
    )
    if winner == "logout":
        assert second == "invalid_credentials"
    else:
        assert first.id == row.id  # Already authorized data is not retroactively cancelled.


def test_distinct_tenants_do_not_share_locks(world):
    a, b, a1, _, b1 = world
    _, token_a = issue(a, a1)
    _, token_b = issue(b, b1)

    def worker():
        try:
            return DjangoConsumerAccessStore().exchange(token_b)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            DjangoConsumerAccessStore().exchange(token_a)
            assert pool.submit(worker).result(10)[0].startswith("cs1_")
    assert ConsumerSession.objects.count() == 2
