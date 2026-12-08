from dataclasses import FrozenInstanceError, replace
from datetime import datetime
from uuid import uuid4

import pytest

from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import InvalidAttributesError, TenantSuspendedError


def test_tenant_creation():
    tenant = Tenant.create(" Alfa ", " ALFA-1 ")
    assert tenant.name == "Alfa"
    assert tenant.slug == "alfa-1"
    assert tenant.status == TenantStatus.ACTIVE
    assert tenant.created_at.utcoffset().total_seconds() == 0


@pytest.mark.parametrize(
    "name,slug",
    [
        ("", "alfa"),
        ("  ", "alfa"),
        ("a" * 256, "alfa"),
        ("Alfa", ""),
        ("Alfa", "a b"),
        ("Alfa", "\u00e1"),
        ("Alfa", "a--b"),
        ("Alfa", "-abc"),
        ("Alfa", "a_1"),
        ("Alfa", "a" * 101),
    ],
)
def test_invalid_tenant(name, slug):
    with pytest.raises(InvalidAttributesError):
        Tenant.create(name, slug)


def test_tenant_transitions():
    tenant = Tenant.create("Alfa", "alfa")
    assert tenant.change_status(TenantStatus.ACTIVE) is tenant
    suspended = tenant.change_status(TenantStatus.SUSPENDED)
    assert suspended.change_status(TenantStatus.SUSPENDED) is suspended
    with pytest.raises(TenantSuspendedError):
        suspended.ensure_active()
    assert suspended.change_status(TenantStatus.ACTIVE).status == TenantStatus.ACTIVE
    with pytest.raises(InvalidAttributesError):
        tenant.change_status("UNKNOWN")
    with pytest.raises(FrozenInstanceError):
        tenant.slug = "other"


def test_creditor_creation_and_transitions():
    tenant_id = uuid4()
    creditor = Creditor.create(tenant_id, " BANK-A_1.X ", " Bank SA ", " Bank ")
    assert creditor.tenant_id == tenant_id
    assert creditor.external_reference == "bank-a_1.x"
    assert creditor.legal_name == "Bank SA"
    assert creditor.display_name == "Bank"
    assert creditor.status == CreditorStatus.ACTIVE
    assert creditor.change_status(CreditorStatus.ACTIVE) is creditor
    inactive = creditor.change_status(CreditorStatus.INACTIVE)
    assert inactive.change_status(CreditorStatus.INACTIVE) is inactive
    assert inactive.change_status(CreditorStatus.ACTIVE).status == CreditorStatus.ACTIVE
    with pytest.raises(FrozenInstanceError):
        creditor.tenant_id = uuid4()
    with pytest.raises(InvalidAttributesError):
        creditor.change_status("UNKNOWN")


@pytest.mark.parametrize(
    "reference,name,display",
    [
        ("", "Bank", ""),
        ("a b", "Bank", ""),
        ("\u00e1", "Bank", ""),
        ("a" * 101, "Bank", ""),
        ("bank", " ", ""),
        ("bank", "a" * 256, ""),
        ("bank", "Bank", "a" * 256),
    ],
)
def test_invalid_creditor(reference, name, display):
    with pytest.raises(InvalidAttributesError):
        Creditor.create(uuid4(), reference, name, display)


@pytest.mark.parametrize("length", [50, 51])
def test_reference_length_is_checked_after_casefold(length):
    reference = "\u00df" * length
    if length == 50:
        creditor = Creditor.create(uuid4(), reference, "Bank")
        assert creditor.external_reference == "ss" * length
    else:
        with pytest.raises(InvalidAttributesError):
            Creditor.create(uuid4(), reference, "Bank")


def test_rehydration_validation():
    tenant = Tenant.create("Alfa", "alfa")
    creditor = Creditor.create(tenant.id, "bank", "Bank")
    for entity in (tenant, creditor):
        with pytest.raises(InvalidAttributesError):
            replace(entity, status="UNKNOWN")
        with pytest.raises(InvalidAttributesError):
            replace(entity, created_at=datetime(2026, 1, 1))
    with pytest.raises(InvalidAttributesError):
        replace(creditor, tenant_id=None)
