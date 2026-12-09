from dataclasses import replace
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.application.ports.portfolio_repository import PortfolioFilters
from modules.debts.domain.exceptions import InvalidPortfolioError, PortfolioNotFoundError
from modules.debts.domain.portfolio import Portfolio as Entity
from modules.debts.infrastructure.django.models import Portfolio
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    TenantContextRequiredError,
    TenantScopeViolationError,
)
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .portfolio_helpers import create, creditor

pytestmark = pytest.mark.django_db


@pytest.fixture
def postgres():
    if connection.vendor != "postgresql":
        pytest.skip("Physical composite integrity requires PostgreSQL")


def test_composite_constraint_catalog(world, postgres):
    with connection.cursor() as cursor:
        cursor.execute("""SELECT convalidated, condeferrable, confdeltype, confupdtype,
            conrelid::regclass::text, confrelid::regclass::text, pg_get_constraintdef(oid)
            FROM pg_constraint WHERE conname = 'portfolio_tenant_creditor_fk'""")
        row = cursor.fetchone()
    assert row[:6] == (True, False, "r", "r", "debts_portfolio", "tenancy_creditor")
    assert (
        "FOREIGN KEY (tenant_id, creditor_id) REFERENCES tenancy_creditor(tenant_id, id)" in row[6]
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'portfolio_tenant_creditor_id_unique'"
        )
        assert cursor.fetchone()[0] == "UNIQUE (tenant_id, creditor_id, id)"


@pytest.mark.parametrize(
    "method",
    [
        "orm_insert",
        "sql_insert",
        "orm_update_creditor",
        "sql_update_tenant",
        "creditor_moves_tenant",
    ],
)
def test_cross_tenant_rejected_by_specific_composite_fk(world, postgres, method):
    a, b, _ = world
    parent, foreign = creditor(a), creditor(b)
    row = create(a, parent)
    values = dict(Portfolio.objects.values().get(pk=row.id))
    values.update(id=uuid4(), creditor_id=foreign.id)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        if method == "orm_insert":
            Portfolio.objects.create(**values)
        elif method == "sql_insert":
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO debts_portfolio (id,tenant_id,creditor_id,external_reference,name,status,created_at,updated_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [
                        values[k]
                        for k in (
                            "id",
                            "tenant_id",
                            "creditor_id",
                            "external_reference",
                            "name",
                            "status",
                            "created_at",
                            "updated_at",
                        )
                    ],
                )
        elif method == "orm_update_creditor":
            Portfolio.objects.filter(pk=row.id).update(creditor_id=foreign.id)
        elif method == "sql_update_tenant":
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE debts_portfolio SET tenant_id=%s WHERE id=%s", [b.id, row.id]
                )
        else:
            Creditor.objects.filter(pk=parent.id).update(tenant_id=b.id)
    assert caught.value.__cause__.diag.constraint_name == "portfolio_tenant_creditor_fk"
    assert Portfolio.objects.count() == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "BAD"},
        {"name": ""},
        {"name": "   "},
        {"external_reference": "bad ref"},
        {"external_reference": "UPPER"},
        {"external_reference": "ref\n"},
        {"updated_at": timezone.now().replace(year=2000)},
        {},
        {"tenant_id": None},
        {"creditor_id": None},
    ],
)
def test_database_checks_and_unique(world, changes):
    a, _, _ = world
    row = create(a)
    values = dict(Portfolio.objects.values().get(pk=row.id))
    values.update(id=uuid4(), **changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        Portfolio.objects.create(**values)
    assert Portfolio.objects.count() == 1


@pytest.mark.parametrize("field", ["tenant_id", "creditor_id"])
def test_missing_fk_target(world, postgres, field):
    a, _, _ = world
    row = create(a)
    # Force deferred conventional FK validation within the test savepoint.
    with pytest.raises(IntegrityError), transaction.atomic():
        Portfolio.objects.filter(pk=row.id).update(**{field: uuid4()})
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("target", ["tenant", "creditor"])
def test_no_delete_cascade_orm_and_direct_sql(world, postgres, target):
    a, _, _ = world
    row = create(a)
    model, pk = (Tenant, a.id) if target == "tenant" else (Creditor, row.creditor_id)
    with pytest.raises(ProtectedError):
        model.objects.get(pk=pk).delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"DELETE FROM {model._meta.db_table} WHERE id=%s", [pk])
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert Portfolio.objects.filter(pk=row.id).exists()


def test_repository_scope_validation_and_unrelated_integrity(world):
    a, b, _ = world
    row = create(a)
    repository = DjangoPortfolioRepository()
    with pytest.raises(TenantScopeViolationError):
        repository.create(TenantContext(b.id), row)
    with pytest.raises(CreditorNotFoundError):
        repository.create(TenantContext(b.id), Entity.create(b.id, row.creditor_id, "ref", "Nome"))
    for operation in (
        lambda: repository.create(None, row),
        lambda: repository.get_by_id(None, row.id),
        lambda: repository.get_by_external_reference(None, row.creditor_id, "ref"),
        lambda: repository.list_page(None, PortfolioFilters(), 0, 20),
        lambda: repository.update(None, row.id, "Nome", None),
    ):
        with pytest.raises(TenantContextRequiredError):
            operation()
    with pytest.raises(PortfolioNotFoundError):
        repository.get_by_id(TenantContext(b.id), row.id)
    with pytest.raises(PortfolioNotFoundError):
        repository.get_by_external_reference(
            TenantContext(b.id), row.creditor_id, row.external_reference
        )
    with pytest.raises(InvalidPortfolioError):
        repository.update(TenantContext(a.id), row.id, None, None)
    with pytest.raises(IntegrityError):
        repository.create(TenantContext(a.id), replace(row, external_reference="different"))
    assert AuditEvent.objects.filter(action="portfolio.create", outcome="SUCCESS").count() == 1
