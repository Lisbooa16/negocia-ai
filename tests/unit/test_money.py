from dataclasses import FrozenInstanceError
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
from modules.shared.domain.money import Money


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
        Decimal("1.000"),
        Decimal("10000000000000000"),
    ],
)
def test_invalid(value):
    with pytest.raises(ValueError):
        Money(value, Currency.BRL)


@pytest.mark.parametrize("value", ["0", "-0", "0.01", "1", "1.20", str(MAX_AMOUNT)])
def test_canonical(value):
    result = Money(Decimal(value), Currency.BRL)
    assert result.amount.as_tuple().exponent == -2
    assert not result.amount.is_signed()
    assert result == Money.from_cents(result.cents)
    assert hash(result) == hash(Money(result.amount, Currency.BRL))
    assert "amount" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.amount = Decimal("2")


@pytest.mark.parametrize(
    "value,expected",
    [("1.004", "1.00"), ("1.005", "1.01"), ("1.006", "1.01"), ("0.004", "0.00"), ("0.005", "0.01")],
)
def test_rounding(value, expected):
    assert Money.from_calculated(Decimal(value), Currency.BRL).amount == Decimal(expected)


def test_ceiling_and_invalid_factory():
    assert Money.from_calculated(
        Decimal("99.999"), Currency.BRL, rounding=ROUND_CEILING
    ).amount == Decimal("100")
    for value in [Decimal("-0.001"), Decimal("9999999999999999.991"), Decimal("NaN"), 1]:
        with pytest.raises(ValueError):
            Money.from_calculated(value, Currency.BRL)
    with pytest.raises(ValueError):
        Money.from_calculated(Decimal("1"), Currency.BRL, rounding=ROUND_DOWN)
    for currency in ["BRL", None]:
        with pytest.raises(ValueError):
            Money(Decimal("1"), currency)
    for cents in [True, -1, 1000000000000000000, "1"]:
        with pytest.raises(ValueError):
            Money.from_cents(cents)


def test_adverse_context_and_default_context():
    original = DefaultContext.copy()
    try:
        DefaultContext.prec = 1
        DefaultContext.Emax = 1
        DefaultContext.Emin = -1
        DefaultContext.traps[Inexact] = True
        DefaultContext.traps[Rounded] = True
        with localcontext() as ctx:
            ctx.prec = 1
            ctx.rounding = ROUND_DOWN
            ctx.Emax = 1
            ctx.Emin = -1
            ctx.traps[Inexact] = ctx.traps[Rounded] = True
            ctx.flags[Inexact] = True
            before = ctx.copy()
            assert Money(MAX_AMOUNT, Currency.BRL).amount == MAX_AMOUNT
            assert exact_amount(MAX_AMOUNT) == MAX_AMOUNT
            assert Money.from_calculated(Decimal("1.005"), Currency.BRL).amount == Decimal("1.01")
            assert ctx == before or (
                ctx.flags == before.flags
                and ctx.traps == before.traps
                and ctx.prec == before.prec
                and ctx.Emin == before.Emin
                and ctx.Emax == before.Emax
            )
    finally:
        for name in ["prec", "rounding", "Emin", "Emax", "capitals", "clamp"]:
            setattr(DefaultContext, name, getattr(original, name))
        DefaultContext.traps = original.traps.copy()
        DefaultContext.flags = original.flags.copy()


def test_factory_boundaries():
    assert Money.from_calculated(Decimal("9999999999999999.989"), Currency.BRL).amount == MAX_AMOUNT
    assert Money.from_calculated(Decimal("-0.000"), Currency.BRL).amount.as_tuple().sign == 0
    for value in [True, None, Decimal("sNaN"), Decimal("Infinity")]:
        with pytest.raises(ValueError):
            Money.from_calculated(value, Currency.BRL)
