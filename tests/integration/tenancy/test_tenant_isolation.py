from dataclasses import replace
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.tenancy.application.resolve_operational_context import ResolveOperationalContext
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.application.use_cases.change_creditor_status import ChangeCreditorStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.list_creditors import ListCreditors
from modules.tenancy.application.use_cases.list_creditors_for_administration import (
    ListCreditorsForAdministration,
)
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    InvalidAttributesError,
    InvalidTenantContextError,
    TenantContextRequiredError,
    TenantNotFoundError,
    TenantScopeViolationError,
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
from modules.tenancy.infrastructure.repositories.tenant_scope import creditor_scope

pytestmark = pytest.mark.django_db


@pytest.fixture
def isolated_data():
    tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
    a = tenants.create(Tenant.create("Synthetic Alfa", "synthetic-alfa"))
    b = tenants.create(Tenant.create("Synthetic Beta", "synthetic-beta"))
    resolver = ResolveOperationalContext(tenants)
    ca, cb = resolver.execute(a.id), resolver.execute(b.id)
    create = CreateCreditor(tenants, creditors)
    a1 = create.execute(ca, "shared", "Alfa 1")
    a2 = create.execute(ca, "second", "Alfa 2")
    b1 = create.execute(cb, "shared", "Beta 1")
    b2 = create.execute(cb, "second", "Beta 2")
    return tenants, creditors, ca, cb, (a1, a2), (b1, b2)


def snapshot():
    return list(models.Creditor.objects.order_by("id").values())


def test_lists_references_and_consecutive_contexts_are_isolated(isolated_data):
    tenants, creditors, ca, cb, a, b = isolated_data
    listing = ListCreditors(tenants, creditors)
    for context, expected in [(ca, a), (cb, b), (ca, a), (cb, b)]:
        assert listing.execute(context) == [expected[1], expected[0]]
        assert creditors.get_by_id(context, expected[0].id) == expected[0]
        assert creditors.get_by_external_reference(context, " SHARED ") == expected[0]
        assert creditors.list_by_tenant(context, CreditorStatus.INACTIVE) == []


@pytest.mark.parametrize("operation", ["lookup", "repository_update", "use_case_update"])
def test_cross_tenant_and_missing_resource_have_identical_error(isolated_data, operation):
    tenants, creditors, ca, _, _, b = isolated_data
    before = snapshot()
    messages = []
    for identifier in (b[0].id, uuid4()):
        with pytest.raises(CreditorNotFoundError) as error:
            if operation == "lookup":
                creditors.get_by_id(ca, identifier)
            elif operation == "repository_update":
                creditors.update_status(ca, identifier, CreditorStatus.INACTIVE)
            else:
                ChangeCreditorStatus(tenants, creditors).execute(
                    ca, identifier, CreditorStatus.INACTIVE
                )
        messages.append(str(error.value))
        assert snapshot() == before
    assert messages == ["Creditor not found", "Creditor not found"]


def test_external_reference_does_not_find_other_tenants_resource(isolated_data):
    _, creditors, ca, cb, _, _ = isolated_data
    other = creditors.create(cb, Creditor.create(cb.tenant_id, "only-beta", "Beta"))
    with pytest.raises(CreditorNotFoundError, match=r"^Creditor not found$"):
        creditors.get_by_external_reference(ca, "only-beta")
    assert creditors.get_by_external_reference(cb, "only-beta") == other


def test_divergent_creation_is_rejected_without_queries(isolated_data, django_assert_num_queries):
    _, creditors, ca, _, _, b = isolated_data
    before = snapshot()
    with django_assert_num_queries(0), pytest.raises(TenantScopeViolationError):
        creditors.create(ca, replace(b[0], id=uuid4(), external_reference="new"))
    assert snapshot() == before


@pytest.mark.parametrize(
    "operation", ["create", "lookup", "reference", "list", "update", "scope", "admin"]
)
@pytest.mark.parametrize("invalid", [None, "invalid", uuid4()])
def test_invalid_context_fails_before_any_query(
    isolated_data, django_assert_num_queries, operation, invalid
):
    _, creditors, _, _, a, _ = isolated_data
    before = snapshot()
    operations = {
        "create": lambda: creditors.create(invalid, a[0]),
        "lookup": lambda: creditors.get_by_id(invalid, a[0].id),
        "reference": lambda: creditors.get_by_external_reference(invalid, "shared"),
        "list": lambda: creditors.list_by_tenant(invalid),
        "update": lambda: creditors.update_status(invalid, a[0].id, CreditorStatus.INACTIVE),
        "scope": lambda: creditor_scope(invalid),
        "admin": lambda: DjangoAdministrativeCreditorReader().list_for_administration(invalid),
    }
    error = TenantContextRequiredError if invalid is None else InvalidTenantContextError
    with django_assert_num_queries(0), pytest.raises(error):
        operations[operation]()
    assert snapshot() == before


@pytest.mark.parametrize("operation", ["create", "lookup", "reference", "list", "update"])
@pytest.mark.parametrize("missing", [True, False])
def test_unavailable_context_cannot_query_or_write_resources(isolated_data, operation, missing):
    tenants, creditors, ca, _, a, _ = isolated_data
    if missing:
        context = TenantContext(uuid4())
    else:
        context = ca
        tenants.update_status(ca.tenant_id, TenantStatus.SUSPENDED)
    before = snapshot()
    operations = {
        "create": lambda: creditors.create(
            context, Creditor.create(context.tenant_id, "new", "New")
        ),
        "lookup": lambda: creditors.get_by_id(context, a[0].id),
        "reference": lambda: creditors.get_by_external_reference(context, "shared"),
        "list": lambda: creditors.list_by_tenant(context),
        "update": lambda: creditors.update_status(context, a[0].id, CreditorStatus.INACTIVE),
    }
    with CaptureQueriesContext(connection) as queries:
        with pytest.raises(TenantNotFoundError if missing else TenantSuspendedError):
            operations[operation]()
    assert not any('"tenancy_creditor"' in query["sql"] for query in queries)
    assert snapshot() == before


def test_suspended_tenant_has_separate_scoped_administrative_read(isolated_data):
    tenants, creditors, ca, _, a, _ = isolated_data
    tenants.update_status(ca.tenant_id, TenantStatus.SUSPENDED)
    with pytest.raises(TenantSuspendedError):
        ListCreditors(tenants, creditors).execute(ca)
    with pytest.raises(TenantSuspendedError):
        ResolveOperationalContext(tenants).execute(ca.tenant_id)
    reader = ListCreditorsForAdministration(tenants, DjangoAdministrativeCreditorReader())
    assert reader.execute(ca) == [a[1], a[0]]
    assert reader.execute(ca, CreditorStatus.INACTIVE) == []
    with pytest.raises(TenantNotFoundError):
        reader.execute(TenantContext(uuid4()))


def test_successful_writes_preserve_both_tenant_ids(isolated_data):
    tenants, creditors, ca, cb, a, b = isolated_data
    change = ChangeCreditorStatus(tenants, creditors)
    change.execute(ca, a[0].id, CreditorStatus.INACTIVE)
    change.execute(cb, b[0].id, CreditorStatus.INACTIVE)
    for context, records in [(ca, a), (cb, b)]:
        for record in records:
            persisted = models.Creditor.objects.get(pk=record.id)
            assert persisted.tenant_id == context.tenant_id
            assert persisted.status == (
                CreditorStatus.INACTIVE if record == records[0] else CreditorStatus.ACTIVE
            )


def test_invalid_status_rejected_before_queries(isolated_data, django_assert_num_queries):
    _, creditors, ca, _, a, _ = isolated_data
    before = snapshot()
    with django_assert_num_queries(0), pytest.raises(InvalidAttributesError):
        creditors.update_status(ca, a[0].id, "INVALID")
    assert snapshot() == before


def test_invalid_uuid_resolver_never_queries(django_assert_num_queries):
    with django_assert_num_queries(0), pytest.raises(InvalidTenantContextError):
        ResolveOperationalContext(DjangoTenantRepository()).execute("not-a-uuid")
