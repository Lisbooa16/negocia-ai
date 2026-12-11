from copy import deepcopy
from dataclasses import replace
from decimal import ROUND_DOWN, Decimal, DefaultContext, Inexact, Rounded, localcontext

import pytest

from modules.negotiation.domain.contracts import (
    InvalidPricingError,
    PricingRejection,
    PricingRejectionReason,
)
from modules.negotiation.domain.discount_calculator import DiscountCalculation, DiscountCalculator
from modules.negotiation.domain.payment_calculator import (
    PaymentCalculator,
    PaymentPlan,
    checked_plan,
)
from modules.negotiation.domain.payment_schedule import PaymentSchedule, PaymentScheduler
from modules.negotiation.domain.pricing_validator import FinancialAcceptance, PricingValidator
from modules.policy.domain.payment_terms import PaymentMode
from modules.shared.domain.currency import Currency
from modules.shared.domain.exact_arithmetic import basis_point_amount, exact_difference
from modules.shared.domain.money import Money
from tests.unit.negotiation.helpers import resolution
from tests.unit.negotiation.test_validator import flow


def exact_flow(balance, pct, mode=PaymentMode.CASH, count=1, **changes):
    source = resolution(balance, **changes)
    discount = DiscountCalculator().requested(source, Decimal(pct))
    assert isinstance(discount, DiscountCalculation)
    plan = PaymentCalculator().calculate(discount, mode, count)
    return source, discount, plan


@pytest.mark.parametrize(
    "pct,net,payable",
    [
        ("50", "0.005", "0.01"),
        ("99.99", "0.000001", None),
        ("50.01", "0.004999", None),
        ("49.99", "0.005001", "0.01"),
    ],
)
def test_subcentavo_is_only_converted_at_payment_boundary(pct, net, payable):
    source, discount, plan = exact_flow("0.01", pct)
    assert discount.net.amount == Decimal(net)
    assert discount.discount.amount == exact_difference(Decimal("0.01"), Decimal(net))
    if payable is None:
        assert isinstance(plan, PricingRejection)
        assert plan.reason is PricingRejectionReason.NON_POSITIVE_PAYABLE
        assert not hasattr(plan, "conversion")
        return
    assert isinstance(plan, PaymentPlan)
    assert plan.exact_total == discount.net
    assert plan.total.amount == Decimal(payable)
    assert plan.conversion_adjustment == exact_difference(plan.total.amount, discount.net.amount)
    assert plan.payable_discount.amount == exact_difference(discount.base.amount, plan.total.amount)
    schedule = PaymentScheduler().generate(plan, source.context.business_date)
    assert isinstance(schedule, PaymentSchedule)
    assert schedule.items[0].amount == plan.total
    assert isinstance(
        PricingValidator().validate(source, discount, plan, schedule), FinancialAcceptance
    )


@pytest.mark.parametrize(
    "pct,exact,payable,adjustment",
    [
        ("91.37", "1.25998", "1.26", "0.00002"),
        ("91.41", "1.25414", "1.25", "-0.00414"),
    ],
)
def test_exact_and_payable_identities(pct, exact, payable, adjustment):
    source, discount, plan = exact_flow("14.60", pct)
    assert plan.exact_total.amount == Decimal(exact)
    assert plan.total.amount == Decimal(payable)
    assert plan.conversion_adjustment == Decimal(adjustment)
    assert plan.discount.discount.amount == exact_difference(discount.base.amount, Decimal(exact))
    assert plan.payable_discount.amount == exact_difference(discount.base.amount, Decimal(payable))
    assert plan.terms.total_amount == Decimal(payable)
    assert checked_plan(plan) == plan
    schedule = PaymentScheduler().generate(plan, source.context.business_date)
    assert isinstance(
        PricingValidator().validate(source, discount, plan, schedule), FinancialAcceptance
    )


def test_minimum_exact_and_payable():
    _, _, plan = exact_flow(
        "100.01", "0", PaymentMode.INSTALLMENTS, 2, min_down_payment_pct=Decimal("10")
    )
    assert plan.minimum_down_payment_exact.amount == Decimal("10.001")
    assert plan.minimum_down_payment_payable.amount == Decimal("10.01")
    assert plan.minimum_down_payment.adjustment == Decimal("0.009")
    assert plan.down_payment.amount == Decimal("10.01")
    assert tuple(p.amount for p in plan.installments) == (Decimal("45"),) * 2


@pytest.mark.parametrize("entry", ["10.000001", "10.001", "0.000001"])
def test_explicit_entry_is_never_rounded(entry):
    _, discount, _ = exact_flow("100.01", "0", min_down_payment_pct=Decimal("10"))
    result = PaymentCalculator().calculate(
        discount, PaymentMode.INSTALLMENTS, 2, Money(Decimal(entry), Currency.BRL)
    )
    assert isinstance(result, PricingRejection)
    assert result.reason.value == "INVALID_DOWN_PAYMENT"


def test_exact_cent_entry_with_trailing_zeros():
    _, discount, _ = exact_flow("100.01", "0")
    plan = PaymentCalculator().calculate(
        discount, PaymentMode.INSTALLMENTS, 2, Money(Decimal("1.000"), Currency.BRL)
    )
    assert isinstance(plan, PaymentPlan)
    assert plan.down_payment.amount.as_tuple().exponent == -2
    assert plan.down_payment.cents == 100


@pytest.mark.parametrize(
    "target,field,value",
    [
        ("conversion", "exact", Money(Decimal("2400.000001"), Currency.BRL)),
        ("conversion", "payable", Money(Decimal("2400.000001"), Currency.BRL)),
        ("conversion", "adjustment", Decimal("0.000001")),
        ("conversion", "adjustment", Decimal("-0.000001")),
        ("conversion", "rounding", "ROUND_CEILING"),
        ("minimum_down_payment", "exact", Money(Decimal("0.000001"), Currency.BRL)),
        ("minimum_down_payment", "payable", Money(Decimal("0.01"), Currency.BRL)),
        ("minimum_down_payment", "adjustment", Decimal("0.000001")),
        ("plan", "payable_discount", Money(Decimal("2600.000001"), Currency.BRL)),
    ],
)
def test_validator_rejects_conversion_and_minimum_tampering(target, field, value):
    values = list(deepcopy(flow()))
    plan = values[2]
    object.__setattr__(plan if target == "plan" else getattr(plan, target), field, value)
    assert PricingValidator().validate(*values).reason is PricingRejectionReason.PAYMENT_MISMATCH


def test_subcent_discount_tampering_with_preserved_sum():
    values = list(deepcopy(flow()))
    object.__setattr__(values[1], "net", Money(Decimal("2400.000001"), Currency.BRL))
    object.__setattr__(values[1], "discount", Money(Decimal("2599.999999"), Currency.BRL))
    assert PricingValidator().validate(*values).reason is PricingRejectionReason.DISCOUNT_MISMATCH


@pytest.mark.parametrize(
    "target,field,value",
    [
        ("plan", "conversion", None),
        ("plan", "payable_discount", None),
        ("plan", "minimum_down_payment", None),
        ("conversion", "adjustment", Decimal("NaN")),
        ("conversion", "exact", None),
        ("conversion", "payable", None),
    ],
)
def test_conversion_structure_is_not_a_commercial_rejection(target, field, value):
    values = list(deepcopy(flow()))
    object.__setattr__(values[2] if target == "plan" else values[2].conversion, field, value)
    with pytest.raises(InvalidPricingError):
        PricingValidator().validate(*values)


def test_context_and_default_context_do_not_change_exact_math():
    expected = exact_flow(
        "14.60", "91.37", PaymentMode.INSTALLMENTS, 2, min_down_payment_pct=Decimal("10")
    )
    original = DefaultContext.copy()
    try:
        DefaultContext.prec = 1
        DefaultContext.Emin = -1
        DefaultContext.Emax = 1
        DefaultContext.traps[Inexact] = DefaultContext.traps[Rounded] = True
        with localcontext() as ctx:
            ctx.prec = 1
            ctx.rounding = ROUND_DOWN
            ctx.Emin = -1
            ctx.Emax = 1
            ctx.traps[Inexact] = ctx.traps[Rounded] = True
            ctx.flags[Rounded] = True
            flags = ctx.flags.copy()
            actual = exact_flow(
                "14.60", "91.37", PaymentMode.INSTALLMENTS, 2, min_down_payment_pct=Decimal("10")
            )
            # Separate resolutions have different UUIDs; compare monetary conditions.
            assert actual[1].net == expected[1].net
            assert actual[1].discount == expected[1].discount
            assert actual[2].conversion == expected[2].conversion
            assert actual[2].minimum_down_payment == expected[2].minimum_down_payment
            assert actual[2].installments == expected[2].installments
            schedule = PaymentScheduler().generate(actual[2], actual[0].context.business_date)
            assert isinstance(PricingValidator().validate(*actual, schedule), FinancialAcceptance)
            assert ctx.flags == flags
    finally:
        for name in ["prec", "rounding", "Emin", "Emax", "capitals", "clamp"]:
            setattr(DefaultContext, name, getattr(original, name))
        DefaultContext.traps = original.traps.copy()
        DefaultContext.flags = original.flags.copy()


def test_extreme_exponents_and_exact_arithmetic_contracts():
    tiny = Money(Decimal("1E-1000000"), Currency.BRL)
    conversion = tiny.to_payable()
    assert conversion.exact == tiny and conversion.payable.cents == 0
    assert conversion.adjustment == tiny.amount.copy_negate()
    assert exact_difference(Decimal("0"), Decimal("0.000")) == 0
    assert exact_difference(Decimal("1.25998"), Decimal("0")) == Decimal("1.25998")
    with pytest.raises(ValueError):
        basis_point_amount(Decimal("1"), True)
    with pytest.raises(ValueError):
        basis_point_amount(Decimal("NaN"), 1)


@pytest.mark.parametrize(
    "field,value",
    [
        ("conversion", None),
        ("payable_discount", None),
        ("payable_discount", Money(Decimal("0"), Currency.BRL)),
    ],
)
def test_plan_construction_preserves_conversion_identity(field, value):
    with pytest.raises(ValueError):
        replace(flow()[2], **{field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("exact", None),
        ("payable", Money(Decimal("2400.0"), Currency.BRL)),
    ],
)
def test_conversion_constructor_rejects_lost_or_noncanonical_values(field, value):
    with pytest.raises(ValueError):
        replace(flow()[2].conversion, **{field: value})
