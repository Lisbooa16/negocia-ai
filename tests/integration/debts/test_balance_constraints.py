from uuid import uuid4

import pytest
from django.db import DataError, IntegrityError, connection, transaction

from modules.debts.infrastructure.django.models import DebtBalanceVersion

from .balance_helpers import update
from .financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Physical constraints require PostgreSQL")


@pytest.fixture
def snapshot(world):
    a, _, users = world
    resources = setup(a)
    debt = create_debt(a, resources[3], resources[2])
    return update(a, users["ma"], debt).snapshot


@pytest.mark.parametrize(
    "status,amount", [("SETTLED", "0"), ("CANCELLED", "0"), ("CANCELLED", "5500")]
)
def test_initial_snapshot_rejects_terminal_states(snapshot, status, amount):
    initial = DebtBalanceVersion.objects.values().get(debt_id=snapshot.debt_id, version=1)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        # Both values satisfy the ordinary status/balance check: isolate V1's rule.
        DebtBalanceVersion.objects.filter(pk=initial["id"]).update(
            status=status, outstanding_amount=amount
        )
    assert caught.value.__cause__.diag.constraint_name == "balance_version_fields"
    assert DebtBalanceVersion.objects.values().get(pk=initial["id"]) == initial


@pytest.mark.parametrize(
    "column,value,expected",
    [
        ("previous_outstanding_amount", None, "balance_version_fields"),
        ("previous_status", None, "balance_version_fields"),
        ("reason_code", None, "balance_reason_status"),
        ("external_update_reference", None, "balance_version_fields"),
        ("actor_id", None, "balance_version_fields"),
        ("source", "INITIAL_REGISTRATION", "balance_version_fields"),
        ("source", "INVALID", "balance_source_valid"),
        ("reason_code", "INVALID", "balance_reason_status"),
        ("reason_code", "SETTLEMENT_CONFIRMED", "balance_reason_status"),
        ("previous_status", "CANCELLED", "balance_version_fields"),
        ("previous_outstanding_amount", "-1", "balance_previous_finite"),
        ("previous_outstanding_amount", "NaN", "balance_previous_finite"),
        ("previous_outstanding_amount", "0", "balance_version_fields"),
        ("outstanding_amount", "-1", "balance_balance_finite"),
        ("outstanding_amount", "NaN", "balance_balance_finite"),
        ("outstanding_amount", "0", "balance_status_balance"),
        ("outstanding_amount", "5500", "balance_update_changes"),
        ("version", 0, "balance_positive_version"),
    ],
)
def test_later_snapshot_checks(snapshot, column, value, expected):
    with (
        pytest.raises(IntegrityError) as caught,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        if column == "previous_outstanding_amount" and value is None:
            # SETTLED avoids the separate OPEN change/CANCELLED preservation checks.
            cursor.execute(
                "UPDATE debts_debtbalanceversion SET status='SETTLED', outstanding_amount=0, reason_code='SETTLEMENT_CONFIRMED' WHERE id=%s",
                [snapshot.id],
            )
        cursor.execute(
            f'UPDATE debts_debtbalanceversion SET "{column}"=%s WHERE id=%s', [value, snapshot.id]
        )
    assert caught.value.__cause__.diag.constraint_name == expected


def test_reason_catalog_independently(snapshot):
    # V1 bypasses the transition matrix, allowing the reason catalog itself to be isolated.
    with (
        pytest.raises(IntegrityError) as caught,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE debts_debtbalanceversion SET reason_code='INVALID' WHERE debt_id=%s AND version=1",
            [snapshot.debt_id],
        )
    assert caught.value.__cause__.diag.constraint_name == "balance_reason_valid"


@pytest.mark.parametrize("field", ["previous_outstanding_amount", "outstanding_amount"])
@pytest.mark.parametrize("value", ["Infinity", "-Infinity", "10000000000000000"])
def test_numeric_limits(snapshot, field, value):
    with pytest.raises(DataError) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            f'UPDATE debts_debtbalanceversion SET "{field}"=%s WHERE id=%s', [value, snapshot.id]
        )
    assert caught.value.__cause__.sqlstate == "22003"


def test_cancel_preservation_and_settlement(snapshot):
    for status, reason, expected in [
        ("CANCELLED", "INVALID_DEBT", "balance_cancel_preserves"),
        ("SETTLED", "SETTLEMENT_CONFIRMED", "balance_status_balance"),
    ]:
        with (
            pytest.raises(IntegrityError) as caught,
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "UPDATE debts_debtbalanceversion SET status=%s, reason_code=%s WHERE id=%s",
                [status, reason, snapshot.id],
            )
        assert caught.value.__cause__.diag.constraint_name == expected


@pytest.mark.parametrize(
    "version,reference,expected",
    [
        (2, "other", "balance_debt_version_unique"),
        (3, "update-001", "balance_debt_reference_unique"),
    ],
)
def test_snapshot_uniqueness(snapshot, version, reference, expected):
    values = DebtBalanceVersion.objects.values().get(pk=snapshot.id)
    values.update(id=uuid4(), version=version, external_update_reference=reference)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        DebtBalanceVersion.objects.create(**values)
    assert caught.value.__cause__.diag.constraint_name == expected


@pytest.mark.parametrize(
    "column,value",
    [
        ("previous_status", "OPEN"),
        ("previous_outstanding_amount", "1"),
        ("reason_code", "BALANCE_CORRECTION"),
        ("external_update_reference", "unexpected"),
    ],
)
def test_initial_null_contract(snapshot, column, value):
    with (
        pytest.raises(IntegrityError) as caught,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            f'UPDATE debts_debtbalanceversion SET "{column}"=%s WHERE debt_id=%s AND version=1',
            [value, snapshot.debt_id],
        )
    assert caught.value.__cause__.diag.constraint_name == "balance_version_fields"
