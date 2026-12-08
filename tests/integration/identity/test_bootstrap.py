import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from modules.identity.infrastructure.django.models import Membership, User
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.tenancy.infrastructure.django.models import Tenant

pytestmark = pytest.mark.django_db


def test_bootstrap_idempotent_and_event(world, caplog, django_capture_on_commit_callbacks):
    a, _, users, _ = world
    Membership.objects.filter(tenant_id=a.id).delete()
    kwargs = {"tenant_slug": a.slug, "username": users["ma"].username, "actor_ref": "operator-001"}
    before = users["ma"].password
    with django_capture_on_commit_callbacks(execute=True):
        call_command("bootstrap_tenant_manager", stdout=StringIO(), **kwargs)
        first = Membership.objects.get(user=users["ma"], tenant_id=a.id)
        call_command("bootstrap_tenant_manager", stdout=StringIO(), **kwargs)
    assert Membership.objects.get(user=users["ma"], tenant_id=a.id).id == first.id
    assert User.objects.get(pk=users["ma"].pk).password == before
    events = [json.loads(r.message) for r in caplog.records if r.name == "negocia.identity"]
    assert len(events) == 1
    assert events[0]["actor_ref"] == "operator-001" and events[0]["actor_verified"] is False
    assert events[0]["actor_id"] is None


@pytest.mark.parametrize(
    "case",
    [
        "missing_tenant",
        "suspended",
        "missing_user",
        "inactive_user",
        "operator",
        "inactive_membership",
        "other_manager",
    ],
)
def test_bootstrap_denials(world, case):
    a, _, users, _ = world
    tenant_slug, username = a.slug, users["ma"].username
    if case == "missing_tenant":
        tenant_slug = "missing"
    elif case == "suspended":
        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    elif case == "missing_user":
        username = "missing"
    elif case == "inactive_user":
        username = users["inactive"].username
    elif case == "operator":
        username = users["oa"].username
    elif case == "inactive_membership":
        username = users["disabled"].username
    else:
        username = users["none"].username
    before = list(Membership.objects.values())
    with pytest.raises(CommandError):
        call_command(
            "bootstrap_tenant_manager",
            tenant_slug=tenant_slug,
            username=username,
            actor_ref="operator-001",
            stdout=StringIO(),
        )
    assert list(Membership.objects.values()) == before


def test_bootstrap_rollback(world, caplog, django_capture_on_commit_callbacks):
    a, _, users, _ = world
    Membership.objects.filter(tenant_id=a.id).delete()
    with (
        django_capture_on_commit_callbacks(execute=True),
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        DjangoMembershipRepository().bootstrap_manager(a.slug, users["ma"].username)
        raise RuntimeError("rollback")
    assert not Membership.objects.filter(tenant_id=a.id).exists()
    assert not any(
        '"result": "success"' in r.message for r in caplog.records if r.name == "negocia.identity"
    )


@pytest.mark.parametrize("field,value", [("role", "ADMIN"), ("status", "PENDING")])
def test_membership_checks(world, field, value):
    a, _, users, _ = world
    with pytest.raises(IntegrityError), transaction.atomic():
        attrs = {"user": users["none"], "tenant_id": a.id, "role": "MANAGER", field: value}
        Membership.objects.create(**attrs)


def test_unique_protection_and_active_filters(world):
    a, _, users, _ = world
    with pytest.raises(IntegrityError), transaction.atomic():
        Membership.objects.create(user=users["ma"], tenant_id=a.id, role="MANAGER")
    with pytest.raises(ProtectedError):
        users["ma"].delete()
    with pytest.raises(ProtectedError):
        Tenant.objects.get(pk=a.id).delete()
    repo = DjangoMembershipRepository()
    assert repo.get_active(users["inactive"].pk, a.id) is None
    assert repo.get_active(users["disabled"].pk, a.id) is None
