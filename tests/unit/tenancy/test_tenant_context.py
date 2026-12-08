from dataclasses import FrozenInstanceError
from unittest.mock import create_autospec
from uuid import uuid4

import pytest

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.resolve_operational_context import ResolveOperationalContext
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.application.use_cases.change_creditor_status import ChangeCreditorStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.list_creditors import ListCreditors
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    InvalidTenantContextError,
    TenantContextRequiredError,
    TenantNotFoundError,
    TenantSuspendedError,
)


def test_context_is_explicit_immutable_and_has_no_permissions():
    identifier = uuid4()
    context = TenantContext(identifier, actor_id=42)
    assert require_context(context) is context
    assert context.tenant_id == identifier
    assert context.actor_id == 42
    with pytest.raises(FrozenInstanceError):
        context.tenant_id = uuid4()
    assert not hasattr(context, "__dict__")
    assert not hasattr(context, "role")
    with pytest.raises(TypeError):
        TenantContext()


@pytest.mark.parametrize("value", [None, "", "invalid", str(uuid4()), 1])
def test_context_requires_uuid_object(value):
    with pytest.raises(InvalidTenantContextError):
        TenantContext(value)


@pytest.mark.parametrize("actor", [True, False, 0, -1, "42", uuid4()])
def test_actor_must_match_internal_user_pk(actor):
    with pytest.raises(InvalidTenantContextError):
        TenantContext(uuid4(), actor)


@pytest.mark.parametrize("value", [None, "", "invalid", 1, object()])
def test_operational_resolver_rejects_invalid_selector_before_repository(value):
    tenants = create_autospec(TenantRepository, instance=True)
    with pytest.raises(InvalidTenantContextError):
        ResolveOperationalContext(tenants).execute(value)
    tenants.get_by_id.assert_not_called()


def test_operational_resolution_checks_tenant_without_claiming_authentication():
    tenants = create_autospec(TenantRepository, instance=True)
    tenant = Tenant.create("Alfa", "alfa")
    tenants.get_by_id.return_value = tenant
    context = ResolveOperationalContext(tenants).execute(str(tenant.id))
    assert context == TenantContext(tenant.id)
    assert context.actor_id is None
    tenants.get_by_id.assert_called_once_with(tenant.id)
    tenants.get_by_id.return_value = tenant.change_status(TenantStatus.SUSPENDED)
    with pytest.raises(TenantSuspendedError):
        ResolveOperationalContext(tenants).execute(tenant.id)
    tenants.get_by_id.side_effect = TenantNotFoundError
    with pytest.raises(TenantNotFoundError):
        ResolveOperationalContext(tenants).execute(uuid4())


@pytest.mark.parametrize("operation", ["create", "list", "change"])
@pytest.mark.parametrize("context", [None, uuid4(), "unresolved", object()])
def test_use_cases_reject_unresolved_context_before_any_port(operation, context):
    tenants = create_autospec(TenantRepository, instance=True)
    creditors = create_autospec(CreditorRepository, instance=True)
    calls = {
        "create": lambda: CreateCreditor(tenants, creditors).execute(context, "bank", "Bank"),
        "list": lambda: ListCreditors(tenants, creditors).execute(context),
        "change": lambda: ChangeCreditorStatus(tenants, creditors).execute(
            context, uuid4(), CreditorStatus.INACTIVE
        ),
    }
    expected = TenantContextRequiredError if context is None else InvalidTenantContextError
    with pytest.raises(expected):
        calls[operation]()
    assert not tenants.mock_calls
    assert not creditors.mock_calls


@pytest.mark.parametrize("operation", ["create", "list", "change"])
@pytest.mark.parametrize("missing", [True, False])
def test_unavailable_tenant_never_reaches_resource_port(operation, missing):
    tenants = create_autospec(TenantRepository, instance=True)
    creditors = create_autospec(CreditorRepository, instance=True)
    tenant = Tenant.create("Alfa", "alfa")
    if missing:
        tenants.get_by_id.side_effect = TenantNotFoundError
    else:
        tenants.get_by_id.return_value = tenant.change_status(TenantStatus.SUSPENDED)
    context = TenantContext(tenant.id)
    calls = {
        "create": lambda: CreateCreditor(tenants, creditors).execute(context, "bank", "Bank"),
        "list": lambda: ListCreditors(tenants, creditors).execute(context),
        "change": lambda: ChangeCreditorStatus(tenants, creditors).execute(
            context, uuid4(), CreditorStatus.INACTIVE
        ),
    }
    with pytest.raises(TenantNotFoundError if missing else TenantSuspendedError):
        calls[operation]()
    assert not creditors.mock_calls


def test_context_identity_and_actor_propagate_to_resource_ports():
    tenants = create_autospec(TenantRepository, instance=True)
    creditors = create_autospec(CreditorRepository, instance=True)
    tenant = Tenant.create("Alfa", "alfa")
    tenants.get_by_id.return_value = tenant
    context = TenantContext(tenant.id, 7)
    creditors.create.side_effect = lambda scope, entity: entity
    result = CreateCreditor(tenants, creditors).execute(context, "bank", "Bank")
    assert result.tenant_id == context.tenant_id
    assert creditors.create.call_args.args[0] is context
    ListCreditors(tenants, creditors).execute(context, CreditorStatus.ACTIVE)
    assert creditors.list_by_tenant.call_args.args[0] is context
    creditors.get_by_id.return_value = result
    ChangeCreditorStatus(tenants, creditors).execute(context, result.id, CreditorStatus.INACTIVE)
    assert creditors.get_by_id.call_args.args[0] is context
    assert creditors.update_status.call_args.args[0] is context


def test_change_rejects_entity_with_divergent_scope_from_port():
    tenants = create_autospec(TenantRepository, instance=True)
    creditors = create_autospec(CreditorRepository, instance=True)
    tenant = Tenant.create("Alfa", "alfa")
    tenants.get_by_id.return_value = tenant
    other = Creditor.create(uuid4(), "bank", "Other")
    creditors.get_by_id.return_value = other
    with pytest.raises(CreditorNotFoundError, match=r"^Creditor not found$"):
        ChangeCreditorStatus(tenants, creditors).execute(
            TenantContext(tenant.id), other.id, CreditorStatus.INACTIVE
        )
    creditors.update_status.assert_not_called()
