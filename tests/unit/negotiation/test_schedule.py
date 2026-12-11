from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta

import pytest

from modules.negotiation.domain.contracts import PricingRejection
from modules.negotiation.domain.discount_calculator import DiscountCalculator
from modules.negotiation.domain.payment_calculator import PaymentCalculator
from modules.negotiation.domain.payment_schedule import (
    PaymentKind,
    PaymentSchedule,
    PaymentScheduler,
)
from modules.policy.domain.payment_terms import PaymentMode as Mode
from modules.shared.domain.money import Money
from tests.unit.negotiation.helpers import resolution


def dated_plan(day, count=5, entry=None, mode=Mode.INSTALLMENTS, deadline=365):
    source = resolution(first_payment_max_days=deadline)
    # Keep policy publication earlier than the financial capture, including max date.
    context = replace(
        source.context,
        business_date=day,
        as_of=datetime(day.year, day.month, day.day, 12, tzinfo=UTC),
    )
    source = replace(source, context=context)
    return PaymentCalculator().calculate(DiscountCalculator().initial(source), mode, count, entry)


@pytest.mark.parametrize(
    "year,day",
    [
        (2027, 28),
        (2027, 29),
        (2027, 30),
        (2027, 31),
        (2028, 28),
        (2028, 29),
        (2028, 30),
        (2028, 31),
    ],
)
def test_monthly_anchor(year, day):
    first = date(year, 1, day)
    plan = dated_plan(first)
    schedule = PaymentScheduler().generate(plan, first)
    assert isinstance(schedule, PaymentSchedule)
    assert schedule.items[0].due_date == first
    assert schedule.items[1].due_date == date(year, 2, 28 if year == 2027 else min(day, 29))
    assert schedule.items[2].due_date == date(year, 3, day)
    assert schedule.items[3].due_date == date(year, 4, min(day, 30))
    assert tuple(i.amount for i in schedule.items) == plan.installments
    assert schedule == PaymentScheduler().generate(plan, first)
    assert "amount" not in repr(schedule)
    with pytest.raises(FrozenInstanceError):
        schedule.first_payment_date = first


@pytest.mark.parametrize("delta,accepted", [(-1, False), (0, True), (15, True), (16, False)])
def test_deadline(delta, accepted):
    first = date(2028, 1, 31)
    plan = dated_plan(first, deadline=15)
    assert (
        isinstance(
            PaymentScheduler().generate(plan, first + timedelta(days=delta)), PaymentSchedule
        )
        == accepted
    )


@pytest.mark.parametrize("deadline", [0, 365])
def test_deadline_extremes(deadline):
    first = date(2028, 1, 1)
    plan = dated_plan(first, deadline=deadline)
    assert isinstance(
        PaymentScheduler().generate(plan, first + timedelta(days=deadline)), PaymentSchedule
    )
    assert isinstance(
        PaymentScheduler().generate(plan, first + timedelta(days=deadline + 1)), PricingRejection
    )


def test_entry_separate_and_year_change():
    first = date(2027, 12, 31)
    plan = dated_plan(first, 24, Money.from_cents(100))
    schedule = PaymentScheduler().generate(plan, first)
    assert len(schedule.items) == 25
    assert schedule.items[0].kind is PaymentKind.DOWN_PAYMENT
    assert schedule.items[0].installment_index is None
    assert schedule.items[1].due_date == date(2028, 1, 31)
    assert schedule.items[2].due_date == date(2028, 2, 29)
    assert schedule.items[3].due_date == date(2028, 3, 31)
    assert [i.installment_index for i in schedule.items[1:]] == list(range(1, 25))
    assert sum(i.amount.cents for i in schedule.items) == plan.total.cents
    zero = dated_plan(first, 24, Money.from_cents(0))
    assert len(PaymentScheduler().generate(zero, first).items) == 24


@pytest.mark.parametrize("first", [date(2028, 1, 1), date(2028, 1, 2), date.max])
def test_cash_weekend_and_max_date(first):
    plan = dated_plan(first, 1, mode=Mode.CASH)
    schedule = PaymentScheduler().generate(plan, first)
    assert len(schedule.items) == 1
    assert schedule.items[0].due_date == first
    assert schedule.items[0].kind is PaymentKind.CASH
    assert schedule.items[0].amount == plan.total


@pytest.mark.parametrize("value", [None, "2028-01-31", datetime(2028, 1, 31), True, 1])
def test_invalid_date(value):
    assert isinstance(
        PaymentScheduler().generate(dated_plan(date(2028, 1, 31)), value), PricingRejection
    )


def test_overflow_has_no_partial_schedule():
    result = PaymentScheduler().generate(dated_plan(date.max), date.max)
    assert isinstance(result, PricingRejection)
    assert not hasattr(result, "items")
