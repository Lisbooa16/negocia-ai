from dataclasses import FrozenInstanceError
from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from modules.negotiation.domain.contracts import InvalidPricingError, PricingRejection
from modules.negotiation.domain.discount_calculator import DiscountCalculation, DiscountCalculator
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_resolution import (
    PolicyResolution,
    PolicyResolutionReason,
    PolicyResolutionStatus,
)
from modules.shared.domain.money import Money
from tests.unit.negotiation.helpers import resolution


@pytest.mark.parametrize(
    "balance,pct,net",
    [
        ("5000", "52", 240000),
        ("0.01", "50", 1),
        ("0.01", "99.99", None),
        ("5000", "0", 500000),
        ("9999999999999999.99", "99.99", 100000000000000),
        ("100", "99.99", 1),
        ("1", "99.99", None),
    ],
)
def test_exact_discount(balance, pct, net):
    original = resolution(balance)
    result = DiscountCalculator().requested(original, Decimal(pct))
    if net is None:
        assert isinstance(result, PricingRejection)
        return
    assert isinstance(result, DiscountCalculation)
    assert result.net.cents == net
    assert result.base.cents == result.net.cents + result.discount.cents
    assert result.provenance.resolution == original
    assert result == DiscountCalculator().requested(original, Decimal(pct))
    assert repr(result) == "DiscountCalculation()"
    with pytest.raises(FrozenInstanceError):
        result.net = Money.from_cents(1)


@pytest.mark.parametrize(
    "value",
    [
        True,
        1,
        1.5,
        "52",
        None,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-1"),
        Decimal("100"),
        Decimal("1.000"),
    ],
)
def test_invalid_percentage(value):
    assert isinstance(DiscountCalculator().requested(resolution(), value), PricingRejection)


@pytest.mark.parametrize(
    "value,accepted", [("10", True), ("50", True), ("9.99", False), ("50.01", False)]
)
def test_inclusive_limits(value, accepted):
    source = resolution(
        discount_min_pct=Decimal("10"),
        discount_initial_pct=Decimal("20"),
        discount_max_pct=Decimal("50"),
    )
    assert (
        isinstance(DiscountCalculator().requested(source, Decimal(value)), DiscountCalculation)
        == accepted
    )


def test_initial_and_negative_resolution():
    source = resolution()
    assert DiscountCalculator().initial(source).net.cents == 240000
    negative = PolicyResolution(
        PolicyResolutionStatus.NO_APPLICABLE_POLICY,
        source.context,
        reason=PolicyResolutionReason.NO_APPLICABLE_POLICY,
    )
    assert isinstance(DiscountCalculator().initial(negative), PricingRejection)
    assert isinstance(DiscountCalculator().requested(negative, Decimal("0")), PricingRejection)
    with pytest.raises(InvalidPricingError):
        DiscountCalculator().initial(None)


def test_corrupt_snapshot():
    source = resolution()
    object.__setattr__(source.context, "balance_version", True)
    with pytest.raises(InvalidPolicyError):
        DiscountCalculator().initial(source)
    source = resolution()
    object.__setattr__(source.context, "outstanding_amount", Decimal("10000000000000000"))
    with pytest.raises(InvalidPolicyError):
        DiscountCalculator().initial(source)
    source = resolution()
    object.__setattr__(source.context, "business_date", source.context.due_date)
    with pytest.raises(InvalidPricingError):
        DiscountCalculator().initial(source)


def test_adverse_decimal():
    source = resolution("9999999999999999.99")
    expected = DiscountCalculator().initial(source)
    with localcontext() as ctx:
        ctx.prec = 1
        ctx.Emin = -1
        ctx.Emax = 1
        ctx.traps[Inexact] = ctx.traps[Rounded] = True
        before = ctx.flags.copy()
        assert DiscountCalculator().initial(source) == expected
        assert ctx.flags == before


@pytest.mark.parametrize("status", ["POLICY_CONFLICT", "DEBT_NOT_ELIGIBLE"])
def test_other_negative_resolutions(status):
    from modules.policy.domain.policy_candidate import DebtIneligibilityReason

    source = resolution()
    negative = PolicyResolution(
        PolicyResolutionStatus(status),
        None if status == "DEBT_NOT_ELIGIBLE" else source.context,
        reason=DebtIneligibilityReason.CLOSED_DEBT
        if status == "DEBT_NOT_ELIGIBLE"
        else PolicyResolutionReason.POLICY_CONFLICT,
    )
    result = DiscountCalculator().initial(negative)
    assert isinstance(result, PricingRejection)
    assert not hasattr(result, "net")
