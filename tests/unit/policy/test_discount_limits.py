from dataclasses import FrozenInstanceError, asdict, replace
from decimal import ROUND_UP, Decimal, Inexact, Rounded, localcontext

import pytest

from modules.policy.domain.discount_limits import (
    DiscountDecision,
    DiscountLimits,
)
from modules.policy.domain.discount_limits import (
    DiscountRejectionReason as Reason,
)
from modules.policy.domain.exceptions import InvalidPolicyError
from tests.unit.policy.helpers import terms
from tests.unit.policy.test_versioning import history

INVALID = [
    10,
    10.0,
    True,
    False,
    "10",
    None,
    *map(
        Decimal,
        [
            "NaN",
            "sNaN",
            "Infinity",
            "-Infinity",
            "-1",
            "100",
            "1.001",
            "10.000",
            "99999999999999999999999999999",
            "1E-999999",
        ],
    ),
]


def limits():
    return DiscountLimits(Decimal("5"), Decimal("10"), Decimal("50"))


@pytest.mark.parametrize("value", INVALID)
@pytest.mark.parametrize("name", ["minimum_pct", "initial_pct", "maximum_pct"])
def test_invalid_configuration(value, name):
    with pytest.raises(InvalidPolicyError):
        replace(limits(), **{name: value})


@pytest.mark.parametrize("values", [(11, 10, 50), (5, 51, 50), (51, 10, 50)])
def test_invalid_order(values):
    with pytest.raises(InvalidPolicyError, match="Invalid discount order"):
        DiscountLimits(*(Decimal(value) for value in values))


@pytest.mark.parametrize("value", INVALID)
def test_invalid_request(value):
    assert limits().evaluate(value) == DiscountDecision(False, None, Reason.INVALID_PERCENTAGE)


@pytest.mark.parametrize(
    "value,reason",
    [
        ("0", Reason.BELOW_MINIMUM),
        ("4.99", Reason.BELOW_MINIMUM),
        ("5", None),
        ("10", None),
        ("35", None),
        ("50", None),
        ("50.01", Reason.ABOVE_MAXIMUM),
        ("60", Reason.ABOVE_MAXIMUM),
        ("99.99", Reason.ABOVE_MAXIMUM),
        ("100", Reason.INVALID_PERCENTAGE),
    ],
)
def test_evaluation(value, reason):
    decision = limits().evaluate(Decimal(value))
    assert decision.accepted is (reason is None)
    assert decision.reason is reason
    assert decision.percentage == (Decimal(value) if reason is None else None)
    if decision.accepted:
        assert decision.percentage.as_tuple().exponent == -2


@pytest.mark.parametrize("value", ["0", "10", "99.99"])
def test_equal_limits(value):
    fixed = DiscountLimits(*(Decimal(value) for _ in range(3)))
    assert fixed.evaluate(Decimal(value)).accepted
    assert not fixed.evaluate(Decimal("9.99") if value == "10" else Decimal("10")).accepted


def test_full_range():
    full = DiscountLimits(Decimal("0"), Decimal("10"), Decimal("99.99"))
    assert full.evaluate(Decimal("0")).accepted
    assert full.evaluate(Decimal("99.99")).accepted


@pytest.mark.parametrize("text", ["10", "10.0", "10.00", "1E+1"])
def test_canonical_and_context_independent(text):
    with localcontext() as context:
        context.prec = 1
        context.rounding = ROUND_UP
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        result = DiscountLimits(Decimal(text), Decimal(text), Decimal(text))
        assert str(result.initial_pct) == "10.00"
        assert str(result.evaluate(Decimal(text)).percentage) == "10.00"
        assert result == DiscountLimits(Decimal("10"), Decimal("10"), Decimal("10"))
        assert not result.evaluate(Decimal("10.001")).accepted
        assert context.prec == 1 and context.rounding == ROUND_UP


@pytest.mark.parametrize(
    "accepted,value,reason",
    [
        (1, None, Reason.INVALID_PERCENTAGE),
        (True, None, None),
        (True, Decimal("10"), Reason.ABOVE_MAXIMUM),
        (False, Decimal("10"), Reason.BELOW_MINIMUM),
        (False, None, None),
        (False, None, "BELOW_MINIMUM"),
        *[(True, value, None) for value in INVALID],
    ],
)
def test_contradictory_decisions_fail(accepted, value, reason):
    with pytest.raises(InvalidPolicyError):
        DiscountDecision(accepted, value, reason)


def test_immutability_and_safe_repr():
    configured = limits()
    decision = configured.evaluate(Decimal("35"))
    for obj, name, value in [
        (configured, "initial_pct", Decimal("20")),
        (decision, "accepted", False),
    ]:
        with pytest.raises(FrozenInstanceError):
            setattr(obj, name, value)
        assert not hasattr(obj, "__dict__")
    assert "35" not in repr(decision)
    assert "50" not in repr(configured)


def test_terms_serialization_and_historical_snapshot():
    _, previous = history()
    snapshot = asdict(previous.terms)
    newer = replace(previous, version=2, terms=terms(discount_max_pct=Decimal("60")))
    assert not previous.terms.discount_limits.evaluate(Decimal("60")).accepted
    assert newer.terms.discount_limits.evaluate(Decimal("60")).accepted
    assert previous.terms.discount_limits.initial_pct == Decimal("10.00")
    assert asdict(previous.terms) == snapshot
    assert "discount_limits" not in snapshot
    assert set(snapshot) == {
        "discount_min_pct",
        "discount_initial_pct",
        "discount_max_pct",
        "max_installments",
        "min_installment_amount",
        "min_down_payment_pct",
        "first_payment_max_days",
        "offer_expiry_hours",
        "currency",
    }
    assert type(previous.terms)(**snapshot) == previous.terms
    with pytest.raises(InvalidPolicyError, match="Invalid discount order"):
        terms(discount_min_pct=Decimal("11"))
