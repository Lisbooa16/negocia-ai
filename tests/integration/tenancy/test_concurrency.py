"""PostgreSQL only: independent thread connections, barriers and observed DB locks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.tenancy.application.use_cases.change_tenant_status import ChangeTenantStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import TenantStatus
from modules.tenancy.domain.exceptions import (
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
                DjangoCreditorRepository().create(Creditor.create(tenant.id, "bank", "Bank"))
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
                return CreateCreditor(tenants, creditors).execute(tenant.id, "bank", "Bank")
            return ChangeTenantStatus(tenants).execute(tenant.id, TenantStatus.SUSPENDED)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            models.Tenant.objects.select_for_update().get(pk=tenant.id)
            if suspension_first:
                tenants.update_status(tenant.id, TenantStatus.SUSPENDED)
            else:
                creditors.create(Creditor.create(tenant.id, "bank", "Bank"))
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
