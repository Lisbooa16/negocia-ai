from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from decimal import Decimal, Inexact, Rounded, localcontext
from uuid import uuid4

import pytest

from modules.negotiation.domain.contracts import InvalidPricingError, PricingRejection
from modules.negotiation.domain.contracts import PricingRejectionReason as Reason
from modules.negotiation.domain.discount_calculator import DiscountCalculator
from modules.negotiation.domain.payment_calculator import PaymentCalculator
from modules.negotiation.domain.payment_schedule import PaymentKind, PaymentScheduler
from modules.negotiation.domain.pricing_validator import FinancialAcceptance, PricingValidator
from modules.policy.domain.payment_terms import PaymentMode as Mode
from modules.policy.domain.policy_resolution import (
    PolicyResolution,
    PolicyResolutionReason,
    PolicyResolutionStatus,
)
from modules.shared.domain.money import Money
from tests.unit.negotiation.helpers import resolution


def flow(mode=Mode.INSTALLMENTS, balance="5000", **changes):
    source = resolution(balance, **changes)
    discount = DiscountCalculator().initial(source)
    plan = PaymentCalculator().calculate(discount, mode, 12 if mode is Mode.INSTALLMENTS else 1)
    schedule = PaymentScheduler().generate(plan, source.context.business_date)
    return source, discount, plan, schedule


@pytest.mark.parametrize("mode", [Mode.CASH, Mode.INSTALLMENTS])
def test_whole_flow(mode):
    values = flow(mode)
    result = PricingValidator().validate(*values)
    assert isinstance(result, FinancialAcceptance)
    assert result == PricingValidator().validate(*values)
    assert repr(result) == "FinancialAcceptance()"
    with pytest.raises(FrozenInstanceError):
        result.plan = values[2]
    assert result.discount.net.cents == 240000
    if mode is Mode.INSTALLMENTS:
        assert tuple(p.cents for p in result.plan.installments) == (20000,) * 12


@pytest.mark.parametrize(
    "part,field,value",
    [
        (1, "nominal_pct", Decimal("51")),
        (1, "net", Money.from_cents(240001)),
        (1, "discount", Money.from_cents(259999)),
        (1, "base", Money.from_cents(500001)),
        (2, "down_payment", Money.from_cents(1)),
        (2, "mode", Mode.CASH),
    ],
)
def test_altered_conditions(part, field, value):
    values = list(deepcopy(flow()))
    object.__setattr__(values[part], field, value)
    result = PricingValidator().validate(*values)
    assert isinstance(result, PricingRejection)
    assert not hasattr(result, "plan")


@pytest.mark.parametrize(
    "mutation", ["value", "missing", "duplicate", "order", "index", "date", "kind"]
)
def test_schedule_tampering(mutation):
    values = list(deepcopy(flow()))
    schedule = values[3]
    items = list(schedule.items)
    if mutation == "value":
        items[0] = replace(items[0], amount=Money.from_cents(20001))
    elif mutation == "missing":
        items.pop()
    elif mutation == "duplicate":
        items[1] = items[0]
    elif mutation == "order":
        items[0], items[1] = items[1], items[0]
    elif mutation == "index":
        items[0] = replace(items[0], installment_index=2)
    elif mutation == "date":
        items[1] = replace(items[1], due_date=items[1].due_date + timedelta(days=1))
    else:
        items[0] = replace(items[0], kind=PaymentKind.CASH, installment_index=None)
    object.__setattr__(schedule, "items", tuple(items))
    assert PricingValidator().validate(*values).reason is Reason.SCHEDULE_MISMATCH


def test_sum_preserving_installment_tamper():
    values = list(deepcopy(flow()))
    plan = values[2]
    installments = list(plan.installments)
    installments[0] = Money.from_cents(20001)
    installments[1] = Money.from_cents(19999)
    object.__setattr__(plan, "installments", tuple(installments))
    assert PricingValidator().validate(*values).reason is Reason.PAYMENT_MISMATCH


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "debt_id",
        "creditor_id",
        "portfolio_id",
        "balance_version",
        "as_of",
        "business_date",
        "outstanding_amount",
    ],
)
def test_crossed_snapshot(field):
    values = list(flow())
    original = values[0]
    context = original.context
    value = (
        uuid4()
        if field.endswith("_id")
        else {
            "balance_version": 4,
            "as_of": context.as_of + timedelta(seconds=1),
            "business_date": context.business_date + timedelta(days=1),
            "outstanding_amount": Decimal("5000.01"),
        }.get(field)
    )
    if field in ("tenant_id", "creditor_id", "portfolio_id"):
        # Create another internally valid resolution, rather than corrupting policy links.
        other = resolution()
        values[0] = other
    elif field == "business_date":
        values[0] = replace(
            original,
            context=replace(context, business_date=value, as_of=context.as_of + timedelta(days=1)),
        )
    else:
        values[0] = replace(original, context=replace(context, **{field: value}))
    assert PricingValidator().validate(*values).reason is Reason.PROVENANCE_MISMATCH


@pytest.mark.parametrize("field", ["id", "version", "terms"])
def test_different_policy_version(field):
    values = list(flow())
    original = values[0]
    version = original.selected.policy_version
    value = {"id": uuid4(), "version": 2, "terms": replace(version.terms, offer_expiry_hours=49)}[
        field
    ]
    row = replace(original.selected, policy_version=replace(version, **{field: value}))
    values[0] = replace(original, selected=row)
    assert PricingValidator().validate(*values).reason is Reason.PROVENANCE_MISMATCH


def test_negative_resolution_and_impossible_policy():
    values = list(flow())
    values[0] = PolicyResolution(
        PolicyResolutionStatus.NO_APPLICABLE_POLICY,
        values[0].context,
        reason=PolicyResolutionReason.NO_APPLICABLE_POLICY,
    )
    assert PricingValidator().validate(*values).reason is Reason.RESOLUTION_NOT_SELECTED
    source = resolution(min_installment_amount=Decimal("5000"))
    discount = DiscountCalculator().initial(source)
    assert isinstance(
        PaymentCalculator().calculate(discount, Mode.INSTALLMENTS, 12), PricingRejection
    )


def test_structure_errors_not_masked():
    values = list(flow())
    values[1] = None
    with pytest.raises(InvalidPricingError, match="Typed financial conditions required"):
        PricingValidator().validate(*values)
    values = list(deepcopy(flow()))
    object.__setattr__(values[2], "installments", [Money.from_cents(1)])
    with pytest.raises(InvalidPricingError):
        PricingValidator().validate(*values)


def test_precedence_and_adverse_context():
    values = list(deepcopy(flow()))
    expected = PricingValidator().validate(*values)
    with localcontext() as ctx:
        ctx.prec = 1
        ctx.Emin = -1
        ctx.Emax = 1
        ctx.traps[Inexact] = ctx.traps[Rounded] = True
        before = ctx.flags.copy()
        assert PricingValidator().validate(*values) == expected
        assert ctx.flags == before
    object.__setattr__(values[1], "net", Money.from_cents(240001))
    object.__setattr__(values[2], "down_payment", Money.from_cents(1))
    assert PricingValidator().validate(*values).reason is Reason.DISCOUNT_MISMATCH
    values[0] = resolution()
    assert PricingValidator().validate(*values).reason is Reason.PROVENANCE_MISMATCH
