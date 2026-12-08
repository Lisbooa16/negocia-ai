from unittest.mock import create_autospec
from uuid import uuid4

import pytest

from modules.tenancy.application.ports.creditor_repository import CreditorRepository
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.application.use_cases.change_creditor_status import ChangeCreditorStatus
from modules.tenancy.application.use_cases.change_tenant_status import ChangeTenantStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.create_tenant import CreateTenant
from modules.tenancy.application.use_cases.list_creditors import ListCreditors
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    DuplicateSlugError,
    TenantNotFoundError,
    TenantSuspendedError,
)


@pytest.fixture
def ports():
    tenants = create_autospec(TenantRepository, instance=True)
    creditors = create_autospec(CreditorRepository, instance=True)
    tenant = Tenant.create("Alfa", "alfa")
    tenants.get_by_id.return_value = tenant
    tenants.create.side_effect = lambda value: value
    creditors.create.side_effect = lambda context, value: value
    return tenants, creditors, tenant


def test_create_tenant(ports):
    tenants, _, _ = ports
    result = CreateTenant(tenants).execute("Alfa", " ALFA ")
    assert result.slug == "alfa"
    tenants.create.assert_called_once_with(result)
    tenants.create.side_effect = DuplicateSlugError
    with pytest.raises(DuplicateSlugError):
        CreateTenant(tenants).execute("Alfa", "alfa")


def test_create_creditor(ports):
    tenants, creditors, tenant = ports
    result = CreateCreditor(tenants, creditors).execute(TenantContext(tenant.id), " BANK ", "Bank")
    assert result.tenant_id == tenant.id
    assert result.external_reference == "bank"
    creditors.create.assert_called_once_with(TenantContext(tenant.id), result)
    creditors.create.side_effect = DuplicateReferenceError
    with pytest.raises(DuplicateReferenceError):
        CreateCreditor(tenants, creditors).execute(TenantContext(tenant.id), "bank", "Bank")


@pytest.mark.parametrize("missing", [True, False])
def test_create_creditor_rejected(ports, missing):
    tenants, creditors, tenant = ports
    if missing:
        tenants.get_by_id.side_effect = TenantNotFoundError
    else:
        tenants.get_by_id.return_value = tenant.change_status(TenantStatus.SUSPENDED)
    with pytest.raises(TenantNotFoundError if missing else TenantSuspendedError):
        CreateCreditor(tenants, creditors).execute(TenantContext(tenant.id), "bank", "Bank")
    creditors.create.assert_not_called()


def test_list_and_status(ports):
    tenants, creditors, tenant = ports
    creditors.list_by_tenant.return_value = []
    assert (
        ListCreditors(tenants, creditors).execute(TenantContext(tenant.id), CreditorStatus.ACTIVE)
        == []
    )
    creditors.list_by_tenant.assert_called_once_with(
        TenantContext(tenant.id), CreditorStatus.ACTIVE
    )
    ChangeTenantStatus(tenants).execute(tenant.id, TenantStatus.SUSPENDED)
    tenants.update_status.assert_called_once_with(tenant.id, TenantStatus.SUSPENDED)
    creditor = Creditor.create(tenant.id, "bank", "Bank")
    creditors.get_by_id.return_value = creditor
    ChangeCreditorStatus(tenants, creditors).execute(
        TenantContext(tenant.id), creditor.id, CreditorStatus.INACTIVE
    )
    creditors.update_status.assert_called_once_with(
        TenantContext(tenant.id), creditor.id, CreditorStatus.INACTIVE
    )


def test_cross_tenant_and_suspension(ports):
    tenants, creditors, tenant = ports
    creditors.get_by_id.side_effect = CreditorNotFoundError
    with pytest.raises(CreditorNotFoundError):
        ChangeCreditorStatus(tenants, creditors).execute(
            TenantContext(tenant.id), uuid4(), CreditorStatus.INACTIVE
        )
    creditors.get_by_id.side_effect = None
    creditors.get_by_id.return_value = Creditor.create(tenant.id, "bank", "Bank")
    tenants.get_by_id.return_value = tenant.change_status(TenantStatus.SUSPENDED)
    with pytest.raises(TenantSuspendedError):
        ChangeCreditorStatus(tenants, creditors).execute(
            TenantContext(tenant.id), uuid4(), CreditorStatus.INACTIVE
        )
    creditors.update_status.assert_not_called()
