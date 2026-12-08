import json
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    DuplicateSlugError,
    TenantNotFoundError,
    TenantSuspendedError,
)
from modules.tenancy.infrastructure.django import models
from modules.tenancy.infrastructure.repositories.django_administrative_creditor_reader import (
    DjangoAdministrativeCreditorReader,
)
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def data():
    tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
    first = tenants.create(Tenant.create("Alfa", "alfa"))
    second = tenants.create(Tenant.create("Beta", "beta"))
    creditor = creditors.create(
        TenantContext(first.id), Creditor.create(first.id, "bank", "Bank", "Display")
    )
    return tenants, creditors, first, second, creditor


def test_mapping_and_isolation(data):
    tenants, creditors, first, second, creditor = data
    assert tenants.get_by_id(first.id) == first
    assert tenants.get_by_slug(" ALFA ") == first
    assert creditors.get_by_id(TenantContext(first.id), creditor.id) == creditor
    assert creditors.get_by_external_reference(TenantContext(first.id), " BANK ") == creditor
    other = creditors.create(TenantContext(second.id), Creditor.create(second.id, "bank", "Other"))
    assert creditors.list_by_tenant(TenantContext(second.id)) == [other]
    assert creditors.list_by_tenant(TenantContext(first.id)) == [creditor]
    for operation in [
        lambda: creditors.get_by_id(TenantContext(second.id), creditor.id),
        lambda: creditors.update_status(
            TenantContext(second.id), creditor.id, CreditorStatus.INACTIVE
        ),
        lambda: creditors.get_by_external_reference(TenantContext(first.id), "missing"),
    ]:
        with pytest.raises(CreditorNotFoundError):
            operation()
    for operation in [lambda: tenants.get_by_id(uuid4()), lambda: tenants.get_by_slug("missing")]:
        with pytest.raises(TenantNotFoundError):
            operation()


def test_duplicates_and_rollback(data):
    tenants, creditors, first, _, creditor = data
    with transaction.atomic():
        with pytest.raises(DuplicateSlugError):
            tenants.create(Tenant.create("Other", "alfa"))
        with pytest.raises(DuplicateReferenceError):
            creditors.create(TenantContext(first.id), Creditor.create(first.id, "BANK", "Other"))
        assert tenants.get_by_id(first.id) == first
        assert creditors.get_by_id(TenantContext(first.id), creditor.id) == creditor
    with patch.object(models.Tenant.objects, "create", side_effect=IntegrityError("other")):
        with pytest.raises(IntegrityError):
            tenants.create(Tenant.create("Gamma", "gamma"))
    with patch.object(models.Creditor.objects, "create", side_effect=IntegrityError("other")):
        with pytest.raises(IntegrityError):
            creditors.create(TenantContext(first.id), Creditor.create(first.id, "new", "Bank"))


def test_status_and_ordering(data):
    tenants, creditors, first, _, creditor = data
    earlier = creditors.create(TenantContext(first.id), Creditor.create(first.id, "aaa", "Bank"))
    assert creditors.list_by_tenant(TenantContext(first.id)) == [earlier, creditor]
    inactive = creditors.update_status(
        TenantContext(first.id), creditor.id, CreditorStatus.INACTIVE
    )
    assert (
        creditors.update_status(TenantContext(first.id), creditor.id, CreditorStatus.INACTIVE)
        == inactive
    )
    assert creditors.list_by_tenant(TenantContext(first.id), CreditorStatus.INACTIVE) == [inactive]
    suspended = tenants.update_status(first.id, TenantStatus.SUSPENDED)
    assert tenants.update_status(first.id, TenantStatus.SUSPENDED) == suspended
    with pytest.raises(TenantSuspendedError):
        creditors.list_by_tenant(TenantContext(first.id))
    assert (
        len(DjangoAdministrativeCreditorReader().list_for_administration(TenantContext(first.id)))
        == 2
    )
    with pytest.raises(TenantSuspendedError):
        creditors.create(TenantContext(first.id), Creditor.create(first.id, "new", "Bank"))
    with pytest.raises(TenantSuspendedError):
        creditors.update_status(TenantContext(first.id), creditor.id, CreditorStatus.ACTIVE)
    tenants.update_status(first.id, TenantStatus.ACTIVE)
    assert (
        creditors.update_status(TenantContext(first.id), creditor.id, CreditorStatus.ACTIVE).status
        == CreditorStatus.ACTIVE
    )
    missing_id = uuid4()
    with pytest.raises(TenantNotFoundError):
        creditors.create(TenantContext(missing_id), Creditor.create(missing_id, "new", "Bank"))
    with pytest.raises(TenantNotFoundError):
        tenants.update_status(uuid4(), TenantStatus.ACTIVE)


def test_database_constraints(data):
    _, _, first, _, creditor = data
    with pytest.raises(ProtectedError):
        models.Tenant.objects.get(pk=first.id).delete()
    for operation in [
        lambda: models.Tenant.objects.filter(pk=first.id).update(status="BAD"),
        lambda: models.Creditor.objects.filter(pk=creditor.id).update(status="BAD"),
        lambda: models.Tenant.objects.create(
            id=uuid4(),
            name="Duplicate",
            slug=first.slug,
            created_at=first.created_at,
            updated_at=first.updated_at,
        ),
        lambda: models.Creditor.objects.create(
            id=uuid4(),
            tenant_id=first.id,
            external_reference="bank",
            legal_name="Bank",
            created_at=first.created_at,
            updated_at=first.updated_at,
        ),
        lambda: models.Creditor.objects.filter(pk=creditor.id).update(tenant_id=None),
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            operation()
    with pytest.raises(IntegrityError), transaction.atomic():
        models.Creditor.objects.filter(pk=creditor.id).update(tenant_id=uuid4())
        from django.db import connection

        connection.check_constraints()


def test_commands_and_errors(data):
    _, _, first, _, creditor = data

    def run(command, **kwargs):
        out = StringIO()
        call_command(command, stdout=out, **kwargs)
        return out.getvalue()

    assert "gamma" in run("create_tenant", name="Gamma", slug="GAMMA")
    assert "new" in run(
        "create_creditor", tenant_slug=first.slug, external_reference="NEW", legal_name="New"
    )
    assert str(creditor.id) in run("list_creditors", tenant_slug=first.slug, status="ACTIVE")
    assert "INACTIVE" in run(
        "change_creditor_status", tenant_slug=first.slug, creditor_id=creditor.id, status="INACTIVE"
    )
    assert "SUSPENDED" in run("change_tenant_status", tenant_slug=first.slug, status="SUSPENDED")
    # The existing command remains an explicit administrative read after suspension.
    assert str(creditor.id) in run("list_creditors", tenant_slug=first.slug, status="INACTIVE")
    for command, kwargs in [
        ("create_tenant", dict(name="Duplicate", slug="alfa")),
        (
            "create_creditor",
            dict(tenant_slug="alfa", external_reference="blocked", legal_name="Bank"),
        ),
        ("list_creditors", dict(tenant_slug="missing")),
        (
            "change_creditor_status",
            dict(tenant_slug="beta", creditor_id=creditor.id, status="ACTIVE"),
        ),
    ]:
        with pytest.raises(CommandError):
            run(command, **kwargs)


def test_structured_events_only_after_commit(data, caplog, django_capture_on_commit_callbacks):
    tenants, _, first, _, _ = data
    with (
        caplog.at_level("INFO", logger="negocia.tenancy"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        tenants.update_status(first.id, TenantStatus.SUSPENDED)
    payload = json.loads(caplog.records[-1].message)
    assert payload["tenant_id"] == str(first.id)
    assert payload["result"] == "success"
    assert payload["timestamp"]
    assert "name" not in payload


def test_rollback_discards_success_events(data, caplog, django_capture_on_commit_callbacks):
    tenants, _, first, _, _ = data
    with caplog.at_level("INFO", logger="negocia.tenancy"):
        with django_capture_on_commit_callbacks(execute=True):
            with pytest.raises(RuntimeError), transaction.atomic():
                tenants.update_status(first.id, TenantStatus.SUSPENDED)
                assert not caplog.records
                raise RuntimeError("Synthetic rollback")
    assert not caplog.records
    assert tenants.get_by_id(first.id).status == TenantStatus.ACTIVE


@pytest.mark.parametrize("kind", ["tenant", "creditor"])
def test_existing_reference_does_not_mask_unrelated_integrity_error(data, kind):
    tenants, creditors, first, _, creditor = data
    manager = models.Tenant.objects if kind == "tenant" else models.Creditor.objects
    error = IntegrityError("Synthetic unrelated constraint failure")
    with patch.object(manager, "create", side_effect=error):
        with pytest.raises(IntegrityError) as raised:
            if kind == "tenant":
                tenants.create(first)
            else:
                creditors.create(TenantContext(creditor.tenant_id), creditor)
    assert raised.value is error


@pytest.mark.parametrize(
    "command",
    ["create_tenant", "create_creditor", "change_tenant_status", "change_creditor_status"],
)
def test_declared_actor_on_mutation_events(
    data, command, caplog, django_capture_on_commit_callbacks
):
    _, _, first, _, creditor = data
    options = {
        "create_tenant": {"name": "Gamma", "slug": "gamma"},
        "create_creditor": {
            "tenant_slug": first.slug,
            "external_reference": "new",
            "legal_name": "Bank",
        },
        "change_tenant_status": {"tenant_slug": first.slug, "status": "SUSPENDED"},
        "change_creditor_status": {
            "tenant_slug": first.slug,
            "creditor_id": creditor.id,
            "status": "INACTIVE",
        },
    }[command]
    with caplog.at_level("INFO", logger="negocia.tenancy"):
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            call_command(command, actor_ref="operator-001", stdout=StringIO(), **options)
        # Context has been reset before deferred commit callbacks run.
        for callback in callbacks:
            callback()
    payload = json.loads(caplog.records[-1].message)
    assert payload["actor_ref"] == "operator-001"
    assert payload["actor_verified"] is False
    assert payload["result"] == "success"


def test_actor_on_rejection_and_no_leak_between_commands(data, caplog):
    from modules.tenancy.infrastructure.audit import event

    with caplog.at_level("INFO", logger="negocia.tenancy"):
        with pytest.raises(CommandError):
            call_command("create_tenant", name="Duplicate", slug="alfa", actor_ref="operator-001")
        assert all(
            json.loads(record.message)["actor_ref"] == "operator-001" for record in caplog.records
        )
        event("synthetic.check", None, None, "rejected")
    payload = json.loads(caplog.records[-1].message)
    assert payload["actor_ref"] is None
    assert payload["actor_verified"] is False


@pytest.mark.parametrize("actor_ref", ["", "x" * 101, "operator\nforged", "operator@example.test"])
def test_invalid_actor_ref_is_rejected_before_mutation(actor_ref):
    with pytest.raises(CommandError):
        call_command("create_tenant", name="Gamma", slug="gamma", actor_ref=actor_ref)
    assert not models.Tenant.objects.filter(slug="gamma").exists()
