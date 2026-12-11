from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models.expressions import RawSQL

from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion

from .helpers import create, creditor, portfolio

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL constraint diagnostics required")


def violation(model, pk, changes, constraint, sql=False):
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        if sql:
            table = model._meta.db_table
            with connection.cursor() as cursor:
                cursor.execute(
                    f'UPDATE "{table}" SET '
                    + ", ".join(f'"{key}"=%s' for key in changes)
                    + ' WHERE "id"=%s',
                    [*changes.values(), pk],
                )
        else:
            changes = {
                key: RawSQL("'NaN'::numeric", [])
                if isinstance(value, Decimal) and value.is_nan()
                else value
                for key, value in changes.items()
            }
            model.objects.filter(pk=pk).update(**changes)
    assert error.value.__cause__.diag.constraint_name == constraint


def test_physical_composite_foreign_keys():
    expected = {
        "policy_tenant_creditor_fk",
        "policy_tenant_creditor_portfolio_fk",
        "policy_version_tenant_policy_fk",
    }
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, convalidated, condeferrable, confupdtype, confdeltype FROM pg_constraint WHERE conname = ANY(%s)",
            [list(expected)],
        )
        rows = cursor.fetchall()
    assert {row[0] for row in rows} == expected
    assert all(row[1:] == (True, False, "r", "r") for row in rows)


@pytest.mark.parametrize("sql", [False, True])
def test_cross_tenant_and_creditor_integrity(world, sql):
    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    root = create(a, users["ma"], parent, grouping).policy
    foreign = creditor(b)
    foreign_group = portfolio(b, foreign)
    for changes, constraint in [
        ({"creditor_id": foreign.id}, "policy_tenant_creditor_fk"),
        ({"portfolio_id": foreign_group.id}, "policy_tenant_creditor_portfolio_fk"),
        ({"portfolio_id": portfolio(a, creditor(a)).id}, "policy_tenant_creditor_portfolio_fk"),
    ]:
        violation(NegotiationPolicy, root.id, changes, constraint, sql)
    general = create(a, users["ma"], parent, reference="general").policy
    assert NegotiationPolicy.objects.get(pk=general.id).portfolio_id is None
    violation(
        NegotiationPolicy, general.id, {"creditor_id": foreign.id}, "policy_tenant_creditor_fk", sql
    )
    version = NegotiationPolicyVersion.objects.get(policy_id=root.id)
    violation(
        NegotiationPolicyVersion,
        version.id,
        {"tenant_id": b.id},
        "policy_version_tenant_policy_fk",
        sql,
    )


@pytest.mark.parametrize(
    "changes,constraint",
    [
        ({"version": 0}, "pv_version_range"),
        ({"status": "OTHER"}, "pv_publication_state"),
        ({"discount_min_pct": Decimal("-0.01")}, "pv_discount_min_pct_range"),
        (
            {"discount_initial_pct": Decimal("-0.01"), "discount_min_pct": Decimal("-0.01")},
            "pv_discount_initial_pct_range",
        ),
        ({"discount_max_pct": Decimal("NaN")}, "pv_discount_max_pct_range"),
        ({"discount_initial_pct": Decimal("60")}, "pv_discount_order"),
        ({"max_installments": 25}, "pv_installments_range"),
        ({"min_installment_amount": Decimal("NaN")}, "pv_installment_amount_range"),
        ({"min_installment_amount": Decimal("0")}, "pv_installment_amount_range"),
        ({"max_installments": 1}, "pv_single_payment_entry"),
        ({"min_down_payment_pct": Decimal("NaN")}, "pv_min_down_payment_pct_range"),
        ({"currency": "USD"}, "pv_currency_brl"),
        ({"first_payment_max_days": 366}, "pv_first_payment_range"),
        ({"offer_expiry_hours": 169}, "pv_offer_expiry_range"),
        ({"min_overdue_days": -1}, "pv_min_overdue_days_range"),
        ({"max_overdue_days": -1}, "pv_max_overdue_days_range"),
        ({"min_overdue_days": 10, "max_overdue_days": 9}, "pv_overdue_order"),
        ({"min_outstanding_amount": Decimal("0")}, "pv_min_outstanding_amount_range"),
        ({"max_outstanding_amount": Decimal("NaN")}, "pv_max_outstanding_amount_range"),
        (
            {"min_outstanding_amount": Decimal("2"), "max_outstanding_amount": Decimal("1")},
            "pv_outstanding_order",
        ),
        ({"priority": -1}, "pv_priority_range"),
        ({"priority": 1001}, "pv_priority_range"),
        ({"created_by_id": 0}, "pv_actor_positive"),
        ({"status": "PUBLISHED"}, "pv_publication_state"),
    ],
)
@pytest.mark.parametrize("sql", [False, True])
def test_version_checks(world, changes, constraint, sql):
    a, _, users = world
    root = create(a, users["ma"], creditor(a)).policy
    version = NegotiationPolicyVersion.objects.get(policy_id=root.id)
    violation(NegotiationPolicyVersion, version.id, changes, constraint, sql)


@pytest.mark.parametrize("sql", [False, True])
def test_timestamp_null_and_identity_checks(world, sql):
    a, _, users = world
    parent = creditor(a)
    root = create(a, users["ma"], parent).policy
    version = NegotiationPolicyVersion.objects.get(policy_id=root.id)
    now = version.created_at
    for changes, constraint in [
        ({"published_at": now}, "pv_publication_state"),
        ({"status": "PUBLISHED", "published_at": now}, "pv_publication_state"),
        ({"status": "PUBLISHED", "effective_from": now}, "pv_publication_state"),
        (
            {
                "status": "PUBLISHED",
                "effective_from": now,
                "published_at": now - timedelta(seconds=1),
            },
            "pv_publication_state",
        ),
        ({"effective_from": now, "effective_until": now}, "pv_effective_order"),
    ]:
        violation(NegotiationPolicyVersion, version.id, changes, constraint, sql)
    second = create(a, users["ma"], parent, reference="second").policy
    violation(
        NegotiationPolicy,
        second.id,
        {"external_reference": root.external_reference},
        "policy_reference_unique",
        sql,
    )
    for changes, constraint in [
        ({"name": "  "}, "policy_nonempty_name"),
        ({"external_reference": "UPPER"}, "policy_valid_reference"),
        ({"external_reference": "ref\n"}, "policy_valid_reference"),
        ({"updated_at": now - timedelta(seconds=1)}, "policy_timestamp_order"),
    ]:
        violation(NegotiationPolicy, root.id, changes, constraint, sql)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        version.id = uuid4()
        version.save(force_insert=True)
    assert error.value.__cause__.diag.constraint_name == "policy_version_unique"
