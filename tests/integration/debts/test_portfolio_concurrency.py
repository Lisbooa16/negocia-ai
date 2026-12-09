from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.exceptions import DuplicatePortfolioError, InactivePortfolioCreditorError
from modules.debts.domain.portfolio import PortfolioStatus
from modules.debts.infrastructure.django.models import Portfolio
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.identity.application.use_cases.resolve_authenticated_context import (
    ResolveAuthenticatedContext,
)
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)

from .portfolio_helpers import create, creditor

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires independent PostgreSQL connections and row locks")


def wait_for_lock(pid):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", [pid])
            row = cursor.fetchone()
        if row and row[0] == "Lock":
            return
        sleep(0.02)
    raise AssertionError("Worker did not block on a PostgreSQL lock")


def race(*operations):
    barrier = Barrier(len(operations))

    def run(operation):
        try:
            barrier.wait(10)
            operation()
            return "success"
        except DuplicatePortfolioError:
            return "duplicate"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        futures = [pool.submit(run, op) for op in operations]
        return [f.result(20) for f in futures]


@pytest.mark.parametrize("mode", ["same_creditor", "distinct_creditors", "distinct_tenants"])
def test_concurrent_creations(world, mode):
    a, b, users = world
    parent = creditor(a)
    second_tenant = b if mode == "distinct_tenants" else a
    second_actor = users["mb"] if mode == "distinct_tenants" else users["ma"]
    second = parent if mode == "same_creditor" else creditor(second_tenant)

    def operation(tenant, actor, parent):
        with authorized_operation(actor.pk, str(tenant.id), "portfolio:create", write=True):
            create(tenant, parent, actor)

    results = race(
        lambda: operation(a, users["ma"], parent),
        lambda: operation(second_tenant, second_actor, second),
    )
    assert sorted(results) == (
        ["duplicate", "success"] if mode == "same_creditor" else ["success", "success"]
    )
    expected = 1 if mode == "same_creditor" else 2
    assert Portfolio.objects.count() == expected
    assert (
        AuditEvent.objects.filter(action="portfolio.create", outcome="SUCCESS").count() == expected
    )


@pytest.mark.parametrize("operation", ["create", "reactivate"])
@pytest.mark.parametrize("winner", ["creditor", "portfolio"])
def test_creditor_inactivation_orders(world, operation, winner, monkeypatch):
    a, _, users = world
    parent = creditor(a)
    existing = create(a, parent) if operation == "reactivate" else None
    if existing:
        DjangoPortfolioRepository().update(
            TenantContext(a.id), existing.id, None, PortfolioStatus.INACTIVE
        )
    before = AuditEvent.objects.filter(
        action="portfolio." + ("create" if operation == "create" else "update"), outcome="SUCCESS"
    ).count()
    preliminary, ready = Event(), Event()
    pids = []
    original = ResolveAuthenticatedContext.execute

    def resolve(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        preliminary.set()
        return result

    monkeypatch.setattr(ResolveAuthenticatedContext, "execute", resolve)

    def portfolio_operation():
        with authorized_operation(
            users["ma"].pk,
            str(a.id),
            "portfolio:" + ("create" if operation == "create" else "update"),
            write=True,
        ) as context:
            if existing:
                return DjangoPortfolioRepository().update(
                    context, existing.id, None, PortfolioStatus.ACTIVE
                )
            return create(a, parent, users["ma"])

    def inactivate():
        return DjangoCreditorRepository().update_status(
            TenantContext(a.id, users["ma"].pk), parent.id, CreditorStatus.INACTIVE
        )

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return portfolio_operation() if winner == "creditor" else inactivate()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if winner == "creditor":
                Tenant.objects.select_for_update().get(pk=a.id)
                Creditor.objects.select_for_update().get(pk=parent.id)
            else:
                portfolio_operation()
            preliminary.clear()
            future = pool.submit(worker)
            assert ready.wait(10)
            if winner == "creditor":
                assert preliminary.wait(10)
            wait_for_lock(pids[0])
            if winner == "creditor":
                inactivate()
        if winner == "creditor":
            with pytest.raises(InactivePortfolioCreditorError):
                future.result(15)
        else:
            future.result(15)
    assert Creditor.objects.get(pk=parent.id).status == "INACTIVE"
    assert Portfolio.objects.count() == (1 if winner == "portfolio" or existing else 0)
    if existing:
        assert Portfolio.objects.get(pk=existing.id).status == (
            "ACTIVE" if winner == "portfolio" else "INACTIVE"
        )
    assert AuditEvent.objects.filter(
        action="portfolio." + ("create" if operation == "create" else "update"), outcome="SUCCESS"
    ).count() == before + (winner == "portfolio")


@pytest.mark.parametrize("change", ["suspension", "revocation", "role"])
def test_authorization_change_before_mutation(world, change, monkeypatch):
    a, _, users = world
    parent = creditor(a)
    existing = create(a, parent) if change != "suspension" else None
    preliminary, ready = Event(), Event()
    pids = []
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
                "portfolio:update" if existing else "portfolio:create",
                write=True,
            ) as context:
                if existing:
                    DjangoPortfolioRepository().update(context, existing.id, "Proibido", None)
                else:
                    create(a, parent, users["ma"])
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
                Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(
                    **({"status": "INACTIVE"} if change == "revocation" else {"role": "OPERATOR"})
                )
        with pytest.raises(AccessDeniedError):
            future.result(15)
    if existing:
        assert Portfolio.objects.get(pk=existing.id).name == existing.name
    else:
        assert not Portfolio.objects.exists()
    assert not AuditEvent.objects.filter(action="portfolio.update", outcome="SUCCESS").exists()


def test_concurrent_updates_preserve_independent_changes(world):
    a, _, users = world
    row = create(a)

    def operation(name, status):
        with authorized_operation(
            users["ma"].pk, str(a.id), "portfolio:update", write=True
        ) as context:
            DjangoPortfolioRepository().update(context, row.id, name, status)

    assert race(
        lambda: operation("Novo Nome", None), lambda: operation(None, PortfolioStatus.INACTIVE)
    ) == ["success", "success"]
    persisted = Portfolio.objects.get(pk=row.id)
    assert persisted.name == "Novo Nome" and persisted.status == "INACTIVE"
    assert AuditEvent.objects.filter(action="portfolio.update", outcome="SUCCESS").count() == 2
