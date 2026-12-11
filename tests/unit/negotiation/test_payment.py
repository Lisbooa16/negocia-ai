from dataclasses import FrozenInstanceError
from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from modules.negotiation.domain.contracts import InvalidPricingError, PricingRejection
from modules.negotiation.domain.discount_calculator import DiscountCalculator
from modules.negotiation.domain.payment_calculator import (
    PaymentCalculator,
    PaymentPlan,
    checked_plan,
)
from modules.policy.domain.payment_terms import PaymentMode as Mode
from modules.shared.domain.money import Money
from tests.unit.negotiation.helpers import resolution


def discounted(balance="100", pct="0", **changes):
    return DiscountCalculator().requested(resolution(balance, **changes), Decimal(pct))


@pytest.mark.parametrize(
    "balance,count",
    [(v, n) for v in ["1", "100", "100.01", "2400", "9999999999999999.99"] for n in [2, 3, 12, 24]],
)
def test_distribution(balance, count):
    discount = discounted(balance)
    plan = PaymentCalculator().calculate(discount, Mode.INSTALLMENTS, count)
    assert isinstance(plan, PaymentPlan)
    cents = [p.cents for p in plan.installments]
    assert sum(cents) + plan.down_payment.cents == plan.total.cents
    assert max(cents) - min(cents) <= 1
    assert cents == sorted(cents, reverse=True)
    assert checked_plan(plan) == plan
    assert plan.discount.provenance == discount.provenance
    assert "amount" not in repr(plan)


def test_business_and_residual_examples():
    plan = PaymentCalculator().calculate(discounted("5000", "52"), Mode.INSTALLMENTS, 12)
    assert tuple(p.cents for p in plan.installments) == (20000,) * 12
    plan = PaymentCalculator().calculate(discounted(), Mode.INSTALLMENTS, 3)
    assert tuple(p.cents for p in plan.installments) == (3334, 3333, 3333)
    plan = PaymentCalculator().calculate(
        discounted("100.01", min_down_payment_pct=Decimal("10")), Mode.INSTALLMENTS, 2
    )
    assert plan.down_payment.cents == 1001
    assert tuple(p.cents for p in plan.installments) == (4500, 4500)


@pytest.mark.parametrize("count", [0, 1, 25, True, 2.0, "2", None])
def test_invalid_count(count):
    assert isinstance(
        PaymentCalculator().calculate(discounted(), Mode.INSTALLMENTS, count), PricingRejection
    )


@pytest.mark.parametrize("entry", [0, 999, 10001])
def test_explicit_invalid_entry(entry):
    source = discounted("100.01", min_down_payment_pct=Decimal("10"))
    result = PaymentCalculator().calculate(source, Mode.INSTALLMENTS, 2, Money.from_cents(entry))
    assert isinstance(result, PricingRejection)
    assert not hasattr(result, "installments")


def test_cash_bypasses_minima():
    source = discounted(
        "0.01", min_down_payment_pct=Decimal("99.99"), min_installment_amount=Decimal("5000")
    )
    plan = PaymentCalculator().calculate(source, Mode.CASH, 1)
    assert plan.total.cents == 1 and plan.down_payment.cents == 0
    assert len(plan.installments) == 1
    for count, entry in [(2, None), (1, Money.from_cents(1))]:
        assert isinstance(
            PaymentCalculator().calculate(source, Mode.CASH, count, entry), PricingRejection
        )
    with pytest.raises(FrozenInstanceError):
        plan.mode = Mode.INSTALLMENTS


@pytest.mark.parametrize(
    "changes,count",
    [
        ({"max_installments": 1}, 2),
        ({"max_installments": 2}, 3),
        ({"min_installment_amount": Decimal("100")}, 2),
    ],
)
def test_policy_limits(changes, count):
    assert isinstance(
        PaymentCalculator().calculate(discounted(**changes), Mode.INSTALLMENTS, count),
        PricingRejection,
    )


def test_small_residual_invalid_inputs_and_tamper():
    source = discounted("0.01")
    assert isinstance(PaymentCalculator().calculate(source, Mode.INSTALLMENTS, 2), PricingRejection)
    assert isinstance(PaymentCalculator().calculate(source, "CASH", 1), PricingRejection)
    assert isinstance(
        PaymentCalculator().calculate(source, Mode.CASH, 1, Decimal("0")), PricingRejection
    )
    with pytest.raises(InvalidPricingError):
        PaymentCalculator().calculate(None, Mode.CASH, 1)
    source = discounted()
    object.__setattr__(source, "net", Money.from_cents(10001))
    with pytest.raises(InvalidPricingError):
        PaymentCalculator().calculate(source, Mode.CASH, 1)


def test_context():
    source = discounted("9999999999999999.99", min_down_payment_pct=Decimal("99.99"))
    expected = PaymentCalculator().calculate(source, Mode.INSTALLMENTS, 24)
    with localcontext() as ctx:
        ctx.prec = 1
        ctx.Emin = -1
        ctx.Emax = 1
        ctx.traps[Inexact] = ctx.traps[Rounded] = True
        flags = ctx.flags.copy()
        assert PaymentCalculator().calculate(source, Mode.INSTALLMENTS, 24) == expected
        assert ctx.flags == flags
