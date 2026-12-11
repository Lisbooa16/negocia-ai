from dataclasses import FrozenInstanceError, replace
from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    Decimal,
    DefaultContext,
    Inexact,
    Rounded,
    localcontext,
)

import pytest

from modules.shared.domain.currency import Currency
from modules.shared.domain.decimals import MAX_AMOUNT, exact_amount
from modules.shared.domain.money import MonetaryConversion, Money


@pytest.mark.parametrize(
    "value",
    [
        0,
        1,
        True,
        1.2,
        "1",
        None,
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-1"),
        Decimal("10000000000000000"),
    ],
)
def test_invalid(value):
    with pytest.raises(ValueError):
        Money(value, Currency.BRL)


@pytest.mark.parametrize(
    "value", ["0", "-0", "0.01", "1", "1.20", "1.000", "1.25998", "0.000001", str(MAX_AMOUNT)]
)
def test_exact_precision(value):
    amount = Decimal(value)
    result = Money(amount, Currency.BRL)
    assert result.amount.as_tuple() == amount.copy_abs().as_tuple()
    assert result == Money(amount, Currency.BRL)
    assert hash(result) == hash(Money(amount, Currency.BRL))
    assert "amount" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.amount = Decimal("2")


@pytest.mark.parametrize(
    "value,cents",
    [
        ("0", 0),
        ("0.00000", 0),
        ("1", 100),
        ("1.0", 100),
        ("1.000", 100),
        ("0.01", 1),
        ("1E+2", 10000),
        (str(MAX_AMOUNT), 999999999999999999),
    ],
)
def test_exact_cents(value, cents):
    result = Money(Decimal(value), Currency.BRL)
    assert result.cents == cents
    assert Money.from_cents(cents) == result


@pytest.mark.parametrize("value", ["1.25998", "0.000001", "0.001", "1E-1000000"])
def test_fractional_cents_never_rounded_implicitly(value):
    with pytest.raises(ValueError, match="exactly representable"):
        _ = Money(Decimal(value), Currency.BRL).cents


@pytest.mark.parametrize(
    "value,payable,adjustment",
    [
        ("1.004", "1.00", "-0.004"),
        ("1.005", "1.01", "0.005"),
        ("1.006", "1.01", "0.004"),
        ("0.004", "0.00", "-0.004"),
        ("0.005", "0.01", "0.005"),
        ("1.25998", "1.26", "0.00002"),
        ("0.000001", "0.00", "-0.000001"),
        ("1.000", "1.00", "0"),
    ],
)
def test_contractual_conversion(value, payable, adjustment):
    original = Money(Decimal(value), Currency.BRL)
    result = original.to_payable()
    assert isinstance(result, MonetaryConversion)
    assert result.exact is original
    assert result.exact.amount.as_tuple() == Decimal(value).as_tuple()
    assert result.payable.amount == Decimal(payable)
    assert result.payable.amount.as_tuple().exponent == -2
    assert result.adjustment == Decimal(adjustment)
    assert value not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.adjustment = Decimal("0")
    with pytest.raises(ValueError):
        replace(result, adjustment=Decimal("99"))


def test_ceiling_bounds_and_types():
    result = Money(Decimal("10.001"), Currency.BRL).to_payable(rounding=ROUND_CEILING)
    assert result.payable.amount == Decimal("10.01")
    assert result.exact.amount == Decimal("10.001") and result.adjustment == Decimal("0.009")
    assert (
        Money(Decimal("9999999999999999.989"), Currency.BRL).to_payable().payable.amount
        == MAX_AMOUNT
    )
    with pytest.raises(ValueError):
        Money(Decimal("1"), Currency.BRL).to_payable(rounding=ROUND_DOWN)
    for currency in ["BRL", None]:
        with pytest.raises(ValueError):
            Money(Decimal("1"), currency)
    for cents in [True, -1, 1000000000000000000, "1"]:
        with pytest.raises(ValueError):
            Money.from_cents(cents)
    for value in [Decimal("1.000"), Decimal("1.25998")]:
        with pytest.raises(ValueError):
            exact_amount(value)


def test_adverse_context_and_default_context():
    original = DefaultContext.copy()
    try:
        DefaultContext.prec = 1
        DefaultContext.Emax = 1
        DefaultContext.Emin = -1
        DefaultContext.traps[Inexact] = DefaultContext.traps[Rounded] = True
        with localcontext() as ctx:
            ctx.prec = 1
            ctx.rounding = ROUND_DOWN
            ctx.Emax = 1
            ctx.Emin = -1
            ctx.traps[Inexact] = ctx.traps[Rounded] = True
            ctx.flags[Inexact] = True
            before = ctx.copy()
            result = Money(Decimal("1.25998"), Currency.BRL).to_payable()
            assert result.exact.amount == Decimal("1.25998")
            assert result.payable.amount == Decimal("1.26")
            assert result.adjustment == Decimal("0.00002")
            assert exact_amount(MAX_AMOUNT) == MAX_AMOUNT
            assert ctx.flags == before.flags and ctx.traps == before.traps
            assert ctx.prec == before.prec and ctx.rounding == before.rounding
            assert ctx.Emin == before.Emin and ctx.Emax == before.Emax
    finally:
        for name in ["prec", "rounding", "Emin", "Emax", "capitals", "clamp"]:
            setattr(DefaultContext, name, getattr(original, name))
        DefaultContext.traps = original.traps.copy()
        DefaultContext.flags = original.flags.copy()
