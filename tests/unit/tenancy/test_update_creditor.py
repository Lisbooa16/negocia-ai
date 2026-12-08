from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.application.use_cases.list_creditors_page import ListCreditorsPage
from modules.tenancy.application.use_cases.update_creditor import UpdateCreditor
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.domain.exceptions import InvalidAttributesError


def test_update_multiple_fields_and_idempotence():
    old = Creditor.create(uuid4(), "bank", "Bank")
    old = replace(
        old,
        created_at=old.created_at - timedelta(seconds=1),
        updated_at=old.updated_at - timedelta(seconds=1),
    )
    assert old.update(legal_name=" Bank ") is old
    changed = old.update(legal_name="New bank", display_name="New", status=CreditorStatus.INACTIVE)
    assert changed.id == old.id and changed.tenant_id == old.tenant_id
    assert changed.external_reference == old.external_reference
    assert changed.created_at == old.created_at and changed.updated_at > old.updated_at
    assert changed.legal_name == "New bank" and changed.status == CreditorStatus.INACTIVE


@pytest.mark.parametrize(
    "attrs",
    [
        {"legal_name": " "},
        {"legal_name": "a" * 256},
        {"display_name": "a" * 256},
        {"status": "unknown"},
    ],
)
def test_invalid_update(attrs):
    old = Creditor.create(uuid4(), "bank", "Bank")
    with pytest.raises(InvalidAttributesError):
        old.update(**attrs)
    assert old.legal_name == "Bank"


@pytest.mark.parametrize("field", ["id", "tenant_id", "external_reference", "created_at"])
def test_immutable_update_arguments(field):
    with pytest.raises(TypeError):
        Creditor.create(uuid4(), "bank", "Bank").update(**{field: "forged"})


def test_update_propagates_context():
    tenants, creditors = Mock(), Mock()
    context, resource = TenantContext(uuid4(), 1), uuid4()
    UpdateCreditor(tenants, creditors).execute(context, resource, legal_name="New")
    creditors.update.assert_called_once_with(
        context, resource, legal_name="New", display_name=None, status=None
    )


@pytest.mark.parametrize("offset,limit", [(-1, 20), (0, 0), (0, 101)])
def test_page_validation(offset, limit):
    repo = Mock()
    with pytest.raises(InvalidAttributesError):
        ListCreditorsPage(repo).execute(TenantContext(uuid4()), None, offset, limit)
    repo.list_page.assert_not_called()
