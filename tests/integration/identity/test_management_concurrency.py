import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from time import monotonic, sleep
from unittest.mock import patch

import pytest
from django.db import connection, connections, transaction
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.identity.domain.exceptions import AccessDeniedError, LastManagerError
from modules.identity.domain.invitations import InvalidInvitationError
from modules.identity.infrastructure.django.models import Invitation, Membership, User
from modules.identity.infrastructure.repositories.invitations import (
    DjangoInvitations,
    revoke,
    token_digest,
)
from modules.identity.infrastructure.repositories.membership_management import (
    DjangoMembershipManagement,
)
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.infrastructure.django.models import Tenant

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def require_postgres():
    if connection.vendor != "postgresql":
        pytest.skip("Requires independent PostgreSQL connections and real row locks")


def pending(tenant, actor, email="new@example.com"):
    raw = secrets.token_urlsafe(32)
    row = Invitation.objects.create(
        tenant_id=tenant.id,
        invited_by=actor,
        email=email,
        role="OPERATOR",
        token_digest=token_digest(raw),
        expires_at=timezone.now() + timedelta(days=1),
    )
    return row, raw


def race(*operations):
    barrier = Barrier(len(operations))

    def run(operation):
        try:
            barrier.wait(10)
            operation()
            return "success"
        except (InvalidInvitationError, AccessDeniedError, LastManagerError):
            return "rejected"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        futures = [pool.submit(run, operation) for operation in operations]
        return [future.result(20) for future in futures]


def update(actor, tenant, target, *, role=None, status=None):
    with authorized_operation(
        actor.pk,
        str(tenant.id),
        "membership:manage",
        write=True,
        target_membership_id=str(target.pk),
    ) as context:
        DjangoMembershipManagement().update(context, target.pk, role, status)


@pytest.mark.parametrize("change", ["role", "status"])
def test_managers_cannot_remove_each_other(world, change):
    a, _, users, _ = world
    first = Membership.objects.get(tenant_id=a.id, user=users["ma"])
    second = Membership.objects.get(tenant_id=a.id, user=users["dual"])
    kwargs = (
        {"role": MembershipRole.OPERATOR}
        if change == "role"
        else {"status": MembershipStatus.INACTIVE}
    )
    results = race(
        lambda: update(users["ma"], a, second, **kwargs),
        lambda: update(users["dual"], a, first, **kwargs),
    )
    assert sorted(results) == ["rejected", "success"]
    assert (
        Membership.objects.filter(
            tenant_id=a.id, role="MANAGER", status="ACTIVE", user__is_active=True
        ).count()
        == 1
    )
    assert (
        AuditEvent.objects.filter(action=f"membership.change_{change}", outcome="SUCCESS").count()
        == 1
    )


def test_only_one_acceptance_commits(world):
    a, _, users, _ = world
    _, raw = pending(a, users["ma"])

    def accept():
        DjangoInvitations().accept(raw, username="new", password="Synthetically-Secure-983!")

    assert sorted(race(accept, accept)) == ["rejected", "success"]
    assert User.objects.filter(email="new@example.com").count() == 1
    assert AuditEvent.objects.filter(action="invitation.accept", outcome="SUCCESS").count() == 1


@pytest.mark.parametrize("mutation", ["reissue", "revoke", "suspend", "disable"])
def test_acceptance_revalidates_after_tenant_lock(world, mutation):
    a, _, users, _ = world
    actor = users["mb"]
    actor.email = "existing@example.com"
    actor.save()
    row, raw = pending(a, users["ma"], actor.email)
    ready, pids = Event(), []

    def worker():
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                DjangoInvitations().accept(raw, actor_id=actor.pk)
                return "success"
            except InvalidInvitationError:
                return "rejected"
        finally:
            connections.close_all()

    with patch("modules.identity.infrastructure.repositories.invitations.deliver"):
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Tenant.objects.select_for_update().get(pk=a.id)
                future = pool.submit(worker)
                assert ready.wait(10)
                deadline = monotonic() + 10
                while True:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", [pids[0]]
                        )
                        if cursor.fetchone() == ("Lock",):
                            break
                    assert monotonic() < deadline
                    sleep(0.01)
                if mutation == "reissue":
                    with authorized_operation(
                        users["ma"].pk, str(a.id), "membership:manage", write=True
                    ) as context:
                        DjangoInvitations().create(context, actor.email, "MANAGER")
                elif mutation == "revoke":
                    revoke(row)
                elif mutation == "suspend":
                    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
                else:
                    User.objects.select_for_update().get(pk=actor.pk)
                    User.objects.filter(pk=actor.pk).update(is_active=False)
            assert future.result(15) == "rejected"
    assert not Membership.objects.filter(user=actor, tenant_id=a.id).exists()
    assert not AuditEvent.objects.filter(action="invitation.accept", outcome="SUCCESS").exists()


@pytest.mark.parametrize("same", ["email", "username"])
def test_concurrent_new_identity_uniqueness(world, same):
    a, b, users, _ = world
    _, one = pending(a, users["ma"], "first@example.com")
    _, two = pending(
        b, users["mb"], "first@example.com" if same == "email" else "second@example.com"
    )
    assert sorted(
        race(
            lambda: DjangoInvitations().accept(
                one, username="first", password="Synthetically-Secure-983!"
            ),
            lambda: DjangoInvitations().accept(
                two,
                username="second" if same == "email" else "first",
                password="Synthetically-Secure-983!",
            ),
        )
    ) == ["rejected", "success"]
    assert AuditEvent.objects.filter(action="invitation.accept", outcome="SUCCESS").count() == 1


def test_concurrent_reissues_leave_one_pending(world):
    a, _, users, _ = world

    def issue():
        with authorized_operation(
            users["ma"].pk, str(a.id), "membership:manage", write=True
        ) as context:
            DjangoInvitations().create(context, "new@example.com", "OPERATOR")

    with patch("modules.identity.infrastructure.repositories.invitations.deliver"):
        assert race(issue, issue) == ["success", "success"]
    assert Invitation.objects.filter(status="PENDING").count() == 1
    assert Invitation.objects.filter(status="REVOKED").count() == 1


def test_shared_users_lock_in_global_primary_key_order(world):
    a, b, users, _ = world
    Membership.objects.create(tenant_id=b.id, user=users["ma"], role="MANAGER")
    Membership.objects.filter(tenant_id=b.id, user=users["dual"]).update(role="MANAGER")
    target_a = Membership.objects.get(tenant_id=a.id, user=users["dual"])
    target_b = Membership.objects.get(tenant_id=b.id, user=users["ma"])
    assert race(
        lambda: update(users["ma"], a, target_a, role=MembershipRole.OPERATOR),
        lambda: update(users["dual"], b, target_b, role=MembershipRole.OPERATOR),
    ) == ["success", "success"]


def test_concurrent_actor_revocation_denies_stale_authorization(world):
    a, _, users, _ = world
    target = Membership.objects.get(tenant_id=a.id, user=users["oa"])
    actor = Membership.objects.get(tenant_id=a.id, user=users["ma"])
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            # Force preliminary authorization before removing access.
            original = __import__(
                "modules.identity.infrastructure.security.authorized_operation",
                fromlist=["ResolveAuthenticatedContext"],
            ).ResolveAuthenticatedContext.execute
            resolved = Event()

            def resolve(self, *args, **kwargs):
                context = original(self, *args, **kwargs)
                resolved.set()
                return context

            def operation():
                try:
                    update(users["ma"], a, target, role=MembershipRole.MANAGER)
                finally:
                    connections.close_all()

            with patch(
                "modules.identity.infrastructure.security.authorized_operation.ResolveAuthenticatedContext.execute",
                resolve,
            ):
                future = pool.submit(operation)
                assert resolved.wait(10)
                update(users["dual"], a, actor, status=MembershipStatus.INACTIVE)
        with pytest.raises(AccessDeniedError):
            future.result(15)
    target.refresh_from_db()
    assert target.role == "OPERATOR"
