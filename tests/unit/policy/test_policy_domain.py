from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import uuid4

import pytest

from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_version import (
    NegotiationPolicyVersion,
    PolicyAggregate,
    PolicyVersionStatus,
)
from modules.policy.domain.selection_criteria import SelectionCriteria
from tests.unit.policy.helpers import terms


def policy():
    return NegotiationPolicy.create(uuid4(), uuid4(), None, " Technical-01 ", " Nome Á ")


def version(root=None):
    root = root or policy()
    return NegotiationPolicyVersion(
        uuid4(),
        root.tenant_id,
        root.id,
        1,
        PolicyVersionStatus.DRAFT,
        terms(),
        SelectionCriteria(),
        100,
        None,
        None,
        1,
        root.created_at,
    )


def test_immutable_normalized_aggregate():
    root = policy()
    aggregate = PolicyAggregate(root, version(root))
    assert root.name == "Nome Á" and root.external_reference == "technical-01"
    assert root.enabled and root.updated_at == root.created_at
    assert aggregate.latest_version.status == PolicyVersionStatus.DRAFT
    assert aggregate.latest_version.published_at is None
    for obj, field, value in [
        (root, "name", "X"),
        (aggregate.latest_version, "priority", 0),
        (terms(), "max_installments", 1),
        (SelectionCriteria(), "min_overdue_days", 1),
    ]:
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, value)
        assert not hasattr(obj, "__dict__")
    assert "Nome" not in repr(root) and "discount" not in repr(aggregate.latest_version)


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", ""),
        ("name", " " * 3),
        ("name", "x" * 256),
        ("name", "bad\nname"),
        ("name", "bad\u200bname"),
        ("external_reference", "ß"),
        ("external_reference", "a b"),
        ("external_reference", "x" * 101),
        ("external_reference", "x\n"),
        ("id", "id"),
        ("tenant_id", None),
        ("creditor_id", 1),
        ("portfolio_id", False),
        ("enabled", 1),
        ("created_at", datetime.now()),
        ("updated_at", datetime(2000, 1, 1, tzinfo=UTC)),
    ],
)
def test_invalid_policy(field, value):
    with pytest.raises(InvalidPolicyError):
        replace(policy(), **{field: value})


@pytest.mark.parametrize(
    "field",
    ["discount_min_pct", "discount_initial_pct", "discount_max_pct", "min_down_payment_pct"],
)
@pytest.mark.parametrize(
    "value",
    [
        1.0,
        True,
        1,
        "1",
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-0.01"),
        Decimal("100"),
        Decimal("1.001"),
        Decimal("1.000"),
    ],
)
def test_invalid_percentages(field, value):
    with pytest.raises(InvalidPolicyError):
        terms(**{field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_installments", 0),
        ("max_installments", 25),
        ("max_installments", True),
        ("max_installments", 2.0),
        ("first_payment_max_days", -1),
        ("first_payment_max_days", 366),
        ("offer_expiry_hours", 0),
        ("offer_expiry_hours", 169),
        ("currency", "USD"),
        ("currency", "BRL"),
        ("min_installment_amount", Decimal("0")),
        ("min_installment_amount", Decimal("1.001")),
        ("min_installment_amount", Decimal("10000000000000000")),
        ("min_installment_amount", Decimal("NaN")),
        ("discount_min_pct", Decimal("11")),
        ("discount_initial_pct", Decimal("51")),
        ("max_installments", 1),
    ],
)
def test_invalid_terms(field, value):
    with pytest.raises(InvalidPolicyError):
        terms(**{field: value})


def test_valid_terms_boundaries_and_decimal_context():
    with localcontext() as ctx:
        ctx.prec = 2
        for percentage in (Decimal("0"), Decimal("99.99")):
            result = terms(
                discount_min_pct=percentage,
                discount_initial_pct=percentage,
                discount_max_pct=percentage,
                min_down_payment_pct=Decimal("0"),
                max_installments=1,
                min_installment_amount=Decimal("9999999999999999.99"),
                first_payment_max_days=365,
                offer_expiry_hours=168,
            )
            assert str(result.discount_max_pct) == format(percentage, ".2f")
            assert str(result.min_installment_amount) == "9999999999999999.99"


@pytest.mark.parametrize(
    "changes",
    [
        {"min_overdue_days": -1},
        {"max_overdue_days": 2**31},
        {"min_overdue_days": True},
        {"max_overdue_days": 1.0},
        {"min_overdue_days": 2, "max_overdue_days": 1},
        {"min_outstanding_amount": Decimal("0")},
        {"max_outstanding_amount": Decimal("NaN")},
        {"min_outstanding_amount": Decimal("1.001")},
        {"min_outstanding_amount": 1.0},
        {"min_outstanding_amount": Decimal("2"), "max_outstanding_amount": Decimal("1")},
    ],
)
def test_invalid_criteria(changes):
    with pytest.raises(InvalidPolicyError):
        SelectionCriteria(**changes)


def test_inclusive_criteria():
    assert SelectionCriteria().min_overdue_days is None
    result = SelectionCriteria(0, 0, Decimal("0.01"), Decimal("0.01"))
    assert result.min_outstanding_amount == result.max_outstanding_amount


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "x"},
        {"tenant_id": None},
        {"policy_id": 1},
        {"version": 0},
        {"version": 2**31},
        {"version": True},
        {"priority": -1},
        {"priority": 1001},
        {"priority": 1.0},
        {"created_by": None},
        {"created_by": True},
        {"created_by": 0},
        {"created_by": 2**63},
        {"status": "DRAFT"},
        {"terms": {}},
        {"criteria": {}},
        {"created_at": datetime.now()},
        {"effective_from": datetime.now()},
        {"published_at": datetime.now(UTC)},
        {"status": PolicyVersionStatus.PUBLISHED},
        {
            "effective_from": datetime(2026, 1, 1, tzinfo=UTC),
            "effective_until": datetime(2026, 1, 1, tzinfo=UTC),
        },
    ],
)
def test_invalid_version(changes):
    with pytest.raises(InvalidPolicyError):
        replace(version(), **changes)


def test_aggregate_identity_and_timestamp_integrity():
    root = policy()
    for changes in (
        {"policy_id": uuid4()},
        {"tenant_id": uuid4()},
        {"created_at": root.created_at - timedelta(seconds=1)},
    ):
        with pytest.raises(InvalidPolicyError):
            PolicyAggregate(root, replace(version(root), **changes))
