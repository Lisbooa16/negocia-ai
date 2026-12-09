from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.exceptions import DuplicateCustomerError
from modules.debts.infrastructure.django.models import Customer, CustomerCPFKey
from modules.debts.infrastructure.repositories.django_customer_repository import (
    DjangoCustomerRepository,
)
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import initialize_key
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.infrastructure.django.models import Tenant

from .conftest import create

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires independent PostgreSQL connections and row/advisory locks")


def race(*operations):
    barrier = Barrier(len(operations))

    def run(operation):
        try:
            barrier.wait(10)
            operation()
            return "success"
        except DuplicateCustomerError:
            return "duplicate"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        futures = [pool.submit(run, operation) for operation in operations]
        return [future.result(20) for future in futures]


@pytest.mark.parametrize("same_tenant", [True, False])
def test_concurrent_identity_creation(world, same_tenant):
    a, b, users = world

    def operation(tenant, actor):
        with authorized_operation(actor.pk, str(tenant.id), "customer:create", write=True):
            create(tenant, actor)

    results = race(
        lambda: operation(a, users["ma"]),
        lambda: operation(a if same_tenant else b, users["ma"] if same_tenant else users["mb"]),
    )
    assert sorted(results) == (["duplicate", "success"] if same_tenant else ["success", "success"])
    expected = 1 if same_tenant else 2
    assert Customer.objects.count() == expected
    assert (
        AuditEvent.objects.filter(action="customer.create", outcome="SUCCESS").count() == expected
    )


def test_concurrent_initialization(world):
    CustomerCPFKey.objects.all().delete()
    assert race(initialize_key, initialize_key) == ["success", "success"]
    assert CustomerCPFKey.objects.count() == 1


def wait_for_lock(pid):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid])
            row = cursor.fetchone()
        if row and row[0] == "Lock":
            return
        sleep(0.02)
    raise AssertionError("worker did not wait on PostgreSQL lock")


@pytest.mark.parametrize("change", ["suspension", "revocation", "role"])
def test_authorization_revalidated_after_concurrent_change(world, change, monkeypatch):
    a, _, users = world
    row = create(a) if change != "suspension" else None
    ready, preliminary = Event(), Event()
    pids = []
    from modules.identity.application.use_cases.resolve_authenticated_context import (
        ResolveAuthenticatedContext,
    )

    original = ResolveAuthenticatedContext.execute

    def resolve(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        preliminary.set()
        return result

    monkeypatch.setattr(ResolveAuthenticatedContext, "execute", resolve)

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            with authorized_operation(
                users["ma"].pk,
                str(a.id),
                "customer:update" if row else "customer:create",
                write=True,
            ) as context:
                if row:
                    DjangoCustomerRepository().update_name(context, row.id, "Proibido")
                else:
                    create(a, users["ma"])
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            future = pool.submit(worker)
            assert ready.wait(10) and preliminary.wait(10)
            wait_for_lock(pids[0])
            if change == "suspension":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            else:
                Membership.objects.filter(user=users["ma"], tenant_id=a.id).update(
                    **({"status": "INACTIVE"} if change == "revocation" else {"role": "OPERATOR"})
                )
        with pytest.raises(AccessDeniedError):
            future.result(15)
    if row:
        assert Customer.objects.get(pk=row.id).full_name == row.full_name
    else:
        assert not Customer.objects.exists()
    assert not AuditEvent.objects.filter(action="customer.update", outcome="SUCCESS").exists()


def test_concurrent_updates_preserve_identity_and_audit(world):
    a, _, users = world
    row = create(a)

    def rename(name):
        with authorized_operation(
            users["ma"].pk, str(a.id), "customer:update", write=True
        ) as context:
            DjangoCustomerRepository().update_name(context, row.id, name)

    assert race(lambda: rename("Primeiro"), lambda: rename("Segundo")) == ["success", "success"]
    persisted = Customer.objects.get(pk=row.id)
    assert persisted.full_name in {"Primeiro", "Segundo"}
    assert persisted.cpf_fingerprint == row.cpf_fingerprint and persisted.tenant_id == row.tenant_id
    assert (
        AuditEvent.objects.filter(
            action="customer.update", outcome="SUCCESS", target_id=row.id
        ).count()
        == 2
    )
