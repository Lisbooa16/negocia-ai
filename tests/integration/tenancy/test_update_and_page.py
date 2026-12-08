from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.exceptions import CreditorNotFoundError, InvalidAttributesError
from modules.tenancy.infrastructure.django import models
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def repository_data():
    tenant = DjangoTenantRepository().create(Tenant.create("Alfa", "alfa"))
    repo = DjangoCreditorRepository()
    context = TenantContext(tenant.id, 1)
    rows = [repo.create(context, Creditor.create(tenant.id, f"bank-{i}", "Bank")) for i in range(4)]
    return repo, context, rows


def test_page_is_sliced_in_database(repository_data):
    repo, context, rows = repository_data
    with CaptureQueriesContext(connection) as queries:
        page, count = repo.list_page(context, None, 1, 2)
    assert count == 4 and page == rows[1:3]
    assert any("LIMIT 2 OFFSET 1" in q["sql"] for q in queries)


def test_domain_failure_rolls_back_all_changes(repository_data):
    repo, context, rows = repository_data
    before = models.Creditor.objects.get(pk=rows[0].id)
    with pytest.raises(InvalidAttributesError):
        repo.update(context, before.id, legal_name=" ", display_name="Changed")
    after = models.Creditor.objects.get(pk=before.id)
    assert after.legal_name == before.legal_name
    assert after.display_name == before.display_name
    assert after.updated_at == before.updated_at


def test_wrong_scope_update_equals_missing(repository_data):
    repo, _, rows = repository_data
    tenant = DjangoTenantRepository().create(Tenant.create("Beta", "beta"))
    for resource in (rows[0].id, uuid4()):
        with pytest.raises(CreditorNotFoundError, match="Creditor not found"):
            repo.update(TenantContext(tenant.id), resource, legal_name="Forged")
    assert models.Creditor.objects.get(pk=rows[0].id).legal_name == "Bank"


@pytest.mark.parametrize("offset,limit", [(-1, 1), (0, 0), (0, 101)])
def test_repository_page_bounds(repository_data, offset, limit):
    repo, context, _ = repository_data
    with pytest.raises(InvalidAttributesError):
        repo.list_page(context, None, offset, limit)
