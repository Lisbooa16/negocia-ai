from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from django.db import connection, connections, transaction

from modules.identity.domain.exceptions import AccessDeniedError, BootstrapConflictError
from modules.identity.infrastructure.django.models import Membership, User
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.update_creditor import UpdateCreditor
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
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
        pytest.skip("Requires real PostgreSQL locks and independent connections")


def wait_lock(pid):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", [pid])
            if cursor.fetchone() == ("Lock",):
                return
        sleep(0.01)
    pytest.fail("Worker did not reach PostgreSQL lock")


@pytest.mark.parametrize("change", ["membership", "role", "user", "tenant"])
@pytest.mark.parametrize("revoke_first", [True, False])
@pytest.mark.parametrize("operation", ["create", "update"])
def test_authorization_and_revocation_serialize(world, change, revoke_first, operation):
    a, _, users, rows = world
    user = users["ma"]
    ready, pids = Event(), []

    def revoke():
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            User.objects.select_for_update().get(pk=user.pk)
            membership = Membership.objects.select_for_update().get(user=user, tenant_id=a.id)
            if change == "membership":
                Membership.objects.filter(pk=membership.pk).update(status="INACTIVE")
            elif change == "role":
                Membership.objects.filter(pk=membership.pk).update(role="OPERATOR")
            elif change == "user":
                User.objects.filter(pk=user.pk).update(is_active=False)
            else:
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")

    def write():
        with authorized_operation(
            user.pk, str(a.id), f"creditor:{operation}", write=True
        ) as context:
            if operation == "create":
                CreateCreditor(DjangoTenantRepository(), DjangoCreditorRepository()).execute(
                    context, "new", "New"
                )
            else:
                UpdateCreditor(DjangoTenantRepository(), DjangoCreditorRepository()).execute(
                    context, rows["a"][0].id, legal_name="New"
                )

    def worker():
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                (write if revoke_first else revoke)()
                return "done"
            except AccessDeniedError:
                return "denied"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            (revoke if revoke_first else write)()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_lock(pids[0])
        assert future.result(timeout=15) == ("denied" if revoke_first else "done")
    if operation == "create":
        assert Creditor.objects.filter(tenant_id=a.id, external_reference="new").exists() is (
            not revoke_first
        )
    else:
        assert (Creditor.objects.get(pk=rows["a"][0].id).legal_name == "New") is (not revoke_first)


@pytest.mark.parametrize("same_user", [True, False])
def test_concurrent_bootstrap(world, same_user):
    a, _, users, _ = world
    Membership.objects.filter(tenant_id=a.id).delete()
    barrier = Barrier(2)

    def worker(username):
        try:
            barrier.wait(10)
            return DjangoMembershipRepository().bootstrap_manager(a.slug, username).id
        except BootstrapConflictError:
            return "conflict"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(worker, users["ma"].username)
        second = pool.submit(worker, users["ma" if same_user else "none"].username)
        results = [first.result(15), second.result(15)]
    assert Membership.objects.filter(tenant_id=a.id).count() == 1
    assert (results[0] == results[1]) is same_user
    assert results.count("conflict") == (0 if same_user else 1)
