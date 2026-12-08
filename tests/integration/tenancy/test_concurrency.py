"""PostgreSQL only: independent thread connections, barriers and observed DB locks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.application.use_cases.change_tenant_status import ChangeTenantStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    DuplicateSlugError,
    TenantSuspendedError,
)
from modules.tenancy.infrastructure.django import models
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires real PostgreSQL row locks and independent connections")


@pytest.mark.parametrize("kind", ["tenant", "creditor"])
def test_concurrent_duplicates(kind):
    tenant = DjangoTenantRepository().create(Tenant.create("Alfa", "alfa"))
    barrier = Barrier(2)

    def worker():
        try:
            barrier.wait(timeout=10)
            if kind == "tenant":
                DjangoTenantRepository().create(Tenant.create("Other", "other"))
            else:
                DjangoCreditorRepository().create(
                    TenantContext(tenant.id), Creditor.create(tenant.id, "bank", "Bank")
                )
            return "created"
        except (DuplicateSlugError, DuplicateReferenceError):
            return "duplicate"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in futures) == ["created", "duplicate"]
    assert (
        models.Tenant.objects.filter(slug="other").count()
        if kind == "tenant"
        else models.Creditor.objects.filter(tenant_id=tenant.id).count()
    ) == 1


def wait_for_lock(pid):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid])
            row = cursor.fetchone()
        if row and row[0] == "Lock":
            return
        sleep(0.01)
    pytest.fail("Worker never reached the PostgreSQL lock")


@pytest.mark.parametrize("suspension_first", [True, False])
def test_suspension_and_creation_serialize(suspension_first):
    tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
    tenant = tenants.create(Tenant.create("Alfa", "alfa"))
    ready = Event()
    pids = []

    def worker():
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            if suspension_first:
                return CreateCreditor(tenants, creditors).execute(
                    TenantContext(tenant.id), "bank", "Bank"
                )
            return ChangeTenantStatus(tenants).execute(tenant.id, TenantStatus.SUSPENDED)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            models.Tenant.objects.select_for_update().get(pk=tenant.id)
            if suspension_first:
                tenants.update_status(tenant.id, TenantStatus.SUSPENDED)
            else:
                creditors.create(
                    TenantContext(tenant.id), Creditor.create(tenant.id, "bank", "Bank")
                )
            future = pool.submit(worker)
            assert ready.wait(timeout=10)
            wait_for_lock(pids[0])
        if suspension_first:
            with pytest.raises(TenantSuspendedError):
                future.result(timeout=15)
        else:
            assert future.result(timeout=15).status == TenantStatus.SUSPENDED
    assert models.Creditor.objects.filter(tenant_id=tenant.id).count() == (
        0 if suspension_first else 1
    )
    assert tenants.get_by_id(tenant.id).status == TenantStatus.SUSPENDED


@pytest.mark.parametrize("suspension_first", [True, False])
def test_resolved_context_status_change_revalidates_under_lock(suspension_first):
    tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
    tenant = tenants.create(Tenant.create("Alfa", "alfa"))
    context = TenantContext(tenant.id)
    creditor = creditors.create(context, Creditor.create(tenant.id, "bank", "Bank"))
    ready = Event()
    pids = []

    def worker():
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            if suspension_first:
                return creditors.update_status(context, creditor.id, CreditorStatus.INACTIVE)
            return tenants.update_status(tenant.id, TenantStatus.SUSPENDED)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            models.Tenant.objects.select_for_update().get(pk=tenant.id)
            if suspension_first:
                tenants.update_status(tenant.id, TenantStatus.SUSPENDED)
            else:
                creditors.update_status(context, creditor.id, CreditorStatus.INACTIVE)
            future = pool.submit(worker)
            assert ready.wait(timeout=10)
            wait_for_lock(pids[0])
        if suspension_first:
            with pytest.raises(TenantSuspendedError):
                future.result(timeout=15)
        else:
            assert future.result(timeout=15).status == TenantStatus.SUSPENDED
    persisted = models.Creditor.objects.get(pk=creditor.id)
    assert persisted.tenant_id == tenant.id
    assert persisted.status == (
        CreditorStatus.ACTIVE if suspension_first else CreditorStatus.INACTIVE
    )
    assert tenants.get_by_id(tenant.id).status == TenantStatus.SUSPENDED


def test_concurrent_tenant_contexts_never_share_scope():
    tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
    a = tenants.create(Tenant.create("Alfa", "alfa"))
    b = tenants.create(Tenant.create("Beta", "beta"))
    ca, cb = TenantContext(a.id), TenantContext(b.id)
    first = creditors.create(ca, Creditor.create(a.id, "shared", "Alfa"))
    second = creditors.create(cb, Creditor.create(b.id, "shared", "Beta"))
    barrier = Barrier(2)

    def worker(context, own, other):
        try:
            barrier.wait(timeout=10)
            with pytest.raises(CreditorNotFoundError):
                creditors.update_status(context, other.id, CreditorStatus.INACTIVE)
            assert creditors.get_by_external_reference(context, "shared") == own
            assert creditors.list_by_tenant(context) == [own]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, ca, first, second), pool.submit(worker, cb, second, first)]
        for future in futures:
            future.result(timeout=15)
    for original in (first, second):
        persisted = models.Creditor.objects.get(pk=original.id)
        assert persisted.tenant_id == original.tenant_id
        assert persisted.status == original.status
        assert persisted.updated_at == original.updated_at
