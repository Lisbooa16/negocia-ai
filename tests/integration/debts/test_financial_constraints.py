from importlib import import_module
from uuid import uuid4

import pytest
from django.db import DataError, IntegrityError, connection, transaction

from modules.debts.infrastructure.django.models import Contract, Debt, DebtBalanceVersion

from .financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Physical constraints require PostgreSQL")


def violation(sql, params, expected):
    with (
        pytest.raises(IntegrityError) as caught,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql, params)
    assert caught.value.__cause__.diag.constraint_name == expected


def test_catalog_all_composite_keys():
    migration = import_module(
        "modules.debts.infrastructure.django.migrations.0005_financial_composite_fks"
    )
    for table, name, columns, parent, targets in migration.KEYS:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT convalidated, condeferrable, confdeltype, confupdtype,
                pg_get_constraintdef(oid) FROM pg_constraint WHERE conname=%s AND conrelid=%s::regclass""",
                [name, table],
            )
            validated, deferred, delete, update, ddl = cursor.fetchone()
        assert (validated, deferred, delete, update) == (True, False, "r", "r")
        assert f"FOREIGN KEY ({columns})" in ddl
        assert f"REFERENCES {parent}({targets})" in ddl
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT convalidated FROM pg_constraint WHERE conname='portfolio_tenant_creditor_fk'"
        )
        assert cursor.fetchone() == (True,)


@pytest.mark.parametrize(
    "resource,column,expected",
    [
        ("contract", "customer_id", "contract_tenant_customer_fk"),
        ("contract", "creditor_id", "contract_tenant_creditor_fk"),
        ("debt", "contract_id", "debt_tenant_contract_fk"),
        ("debt", "portfolio_id", "debt_tenant_portfolio_fk"),
        ("debtbalanceversion", "debt_id", "balance_tenant_debt_fk"),
    ],
)
def test_cross_tenant_updates(world, resource, column, expected):
    a, b, _ = world
    own = setup(a)
    other = setup(b)
    d1 = create_debt(a, own[3], own[2])
    d2 = create_debt(b, other[3], other[2])
    if resource == "contract":
        from .financial_helpers import create_contract

        own = (*own[:3], create_contract(a, own[0], own[1], reference="independent"))
    if resource == "debtbalanceversion":
        # Keep a valid V2 while avoiding the other debt's V1 uniqueness key.
        DebtBalanceVersion.objects.filter(debt_id=d1.id).update(
            version=2,
            source="EXTERNAL",
            previous_outstanding_amount="6000.00",
            previous_status="OPEN",
            reason_code="CREDITOR_BALANCE_UPDATE",
            external_update_reference="cross-tenant-fixture",
            actor_id=1,
        )
    row = {
        "contract": own[3].id,
        "debt": d1.id,
        "debtbalanceversion": DebtBalanceVersion.objects.get(debt_id=d1.id).id,
    }[resource]
    value = {
        "customer_id": other[1].id,
        "creditor_id": other[0].id,
        "contract_id": other[3].id,
        "portfolio_id": other[2].id,
        "debt_id": d2.id,
    }[column]
    violation(f"UPDATE debts_{resource} SET {column}=%s WHERE id=%s", [value, row], expected)


def test_cross_creditor_and_parent_protection(world):
    a, b, _ = world
    own = setup(a)
    from .financial_helpers import create_contract
    from .portfolio_helpers import create, creditor

    parent = creditor(a)
    grouping = create(a, parent)
    contract = create_contract(a, parent, own[1])
    debt = create_debt(a, own[3], own[2])
    violation(
        "UPDATE debts_debt SET portfolio_id=%s WHERE id=%s",
        [grouping.id, debt.id],
        "debt_tenant_portfolio_fk",
    )
    violation(
        "UPDATE debts_debt SET contract_id=%s WHERE id=%s",
        [contract.id, debt.id],
        "debt_tenant_contract_fk",
    )
    for table, row, expected in [
        ("debts_contract", own[3].id, "debt_tenant_contract_fk"),
        ("debts_portfolio", own[2].id, "debt_tenant_portfolio_fk"),
        ("debts_debt", debt.id, "balance_tenant_debt_fk"),
        ("debts_customer", own[1].id, "contract_tenant_customer_fk"),
    ]:
        violation(f"DELETE FROM {table} WHERE id=%s", [row], expected)
    violation(
        "UPDATE debts_customer SET tenant_id=%s WHERE id=%s",
        [b.id, own[1].id],
        "contract_tenant_customer_fk",
    )


@pytest.mark.parametrize(
    "table,column,value,expected",
    [
        ("debt", "original_amount", "0", "debt_original_finite"),
        ("debt", "original_amount", "-1", "debt_original_finite"),
        ("debt", "original_amount", "NaN", "debt_original_finite"),
        ("debt", "outstanding_amount", "-1", "debt_balance_finite"),
        ("debt", "outstanding_amount", "NaN", "debt_balance_finite"),
        ("debt", "outstanding_amount", "0", "debt_status_balance"),
        ("debt", "status", "SETTLED", "debt_status_balance"),
        ("debt", "status", "INVALID", "debt_status_valid"),
        ("debt", "currency", "USD", "debt_currency_valid"),
        ("debt", "balance_version", 0, "debt_positive_version"),
        ("debtbalanceversion", "outstanding_amount", "NaN", "balance_balance_finite"),
        ("debtbalanceversion", "outstanding_amount", "-1", "balance_balance_finite"),
        ("debtbalanceversion", "outstanding_amount", "0", "balance_status_balance"),
        ("debtbalanceversion", "status", "SETTLED", "balance_status_balance"),
        ("debtbalanceversion", "currency", "USD", "balance_currency_valid"),
        ("debtbalanceversion", "source", "INVALID", "balance_source_valid"),
        ("debtbalanceversion", "version", 0, "balance_positive_version"),
        ("debtbalanceversion", "actor_id", 0, "balance_positive_actor"),
        ("debtbalanceversion", "external_update_reference", "bad ref", "balance_reference_valid"),
        ("contract", "external_reference", "bad ref", "contract_valid_reference"),
        ("debt", "external_reference", "bad ref", "debt_valid_reference"),
    ],
)
def test_individual_checks(world, table, column, value, expected):
    a, _, _ = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    row = {
        "contract": resources[3].id,
        "debt": debt.id,
        "debtbalanceversion": DebtBalanceVersion.objects.get(debt_id=debt.id).id,
    }[table]
    violation(f"UPDATE debts_{table} SET {column}=%s WHERE id=%s", [value, row], expected)


@pytest.mark.parametrize("value", ["Infinity", "-Infinity", "10000000000000000.00"])
@pytest.mark.parametrize("column", ["original_amount", "outstanding_amount"])
def test_numeric_overflow(world, value, column):
    a, _, _ = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    with pytest.raises(DataError) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"UPDATE debts_debt SET {column}=%s WHERE id=%s", [value, debt.id])
    assert caught.value.__cause__.sqlstate == "22003"


@pytest.mark.parametrize("model", [Contract, Debt, DebtBalanceVersion])
def test_nulls_separate_from_checks(world, model):
    a, _, _ = world
    resources = setup(a)
    create_debt(a, resources[3], resources[2])
    row = model.objects.first()
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        model.objects.filter(pk=row.pk).update(tenant_id=None)
    assert caught.value.__cause__.sqlstate == "23502"


@pytest.mark.parametrize(
    "model,expected",
    [
        (Contract, "contract_reference_unique"),
        (Debt, "debt_reference_unique"),
        (DebtBalanceVersion, "balance_debt_version_unique"),
    ],
)
def test_direct_orm_uniqueness(world, model, expected):
    a, _, _ = world
    resources = setup(a)
    create_debt(a, resources[3], resources[2])
    values = model.objects.values().first()
    values["id"] = uuid4()
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        model.objects.create(**values)
    assert caught.value.__cause__.diag.constraint_name == expected
