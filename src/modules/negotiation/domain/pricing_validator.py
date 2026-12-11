"""Recompute all conditions from the original resolution; never authorize offers."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus
from modules.shared.domain.money import MonetaryConversion, Money

from .contracts import (
    FinancialProvenance,
    InvalidPricingError,
    PricingRejection,
    PricingRejectionReason,
    checked_resolution,
)
from .discount_calculator import DiscountCalculation, DiscountCalculator
from .payment_calculator import PaymentCalculator, PaymentPlan
from .payment_schedule import (
    BusinessDayConvention,
    PaymentSchedule,
    PaymentScheduler,
    ScheduledPayment,
)


@dataclass(frozen=True, slots=True)
class FinancialAcceptance:
    """Financial validation only; no eligibility, reservation or offer credential."""

    discount: DiscountCalculation = field(repr=False)
    plan: PaymentPlan = field(repr=False)
    schedule: PaymentSchedule = field(repr=False)

    def __post_init__(self) -> None:
        if (
            type(self.discount) is not DiscountCalculation
            or type(self.plan) is not PaymentPlan
            or type(self.schedule) is not PaymentSchedule
        ):
            raise InvalidPricingError("Typed accepted conditions required")
        if self.plan.discount != self.discount or self.schedule.plan != self.plan:
            raise InvalidPricingError("Inconsistent accepted conditions")


def validate_shape(
    discount: DiscountCalculation, plan: PaymentPlan, schedule: PaymentSchedule
) -> None:
    if (
        type(discount) is not DiscountCalculation
        or type(plan) is not PaymentPlan
        or type(schedule) is not PaymentSchedule
        or type(schedule.plan) is not PaymentPlan
    ):
        raise InvalidPricingError("Typed financial conditions required")
    for current in (discount, plan.discount, schedule.plan.discount):
        if (
            type(current) is not DiscountCalculation
            or type(current.provenance) is not FinancialProvenance
        ):
            raise InvalidPricingError("Typed discount provenance required")
        checked_resolution(current.provenance.resolution)
        for money in (current.base, current.discount, current.net):
            if type(money) is not Money:
                raise InvalidPricingError("Typed monetary conditions required")
            Money(money.amount, money.currency)
    for current_plan in (plan, schedule.plan):
        for conversion in (current_plan.conversion, current_plan.minimum_down_payment):
            if type(conversion) is not MonetaryConversion:
                raise InvalidPricingError("Typed monetary conversion required")
            if (
                not isinstance(conversion.adjustment, Decimal)
                or not conversion.adjustment.is_finite()
            ):
                raise InvalidPricingError("Finite conversion adjustment required")
            for money in (conversion.exact, conversion.payable):
                if type(money) is not Money:
                    raise InvalidPricingError("Typed conversion values required")
                Money(money.amount, money.currency)
        if type(current_plan.payable_discount) is not Money:
            raise InvalidPricingError("Typed payable discount required")
        Money(current_plan.payable_discount.amount, current_plan.payable_discount.currency)
        if (
            type(current_plan.installments) is not tuple
            or not 1 <= len(current_plan.installments) <= 24
        ):
            raise InvalidPricingError("Bounded immutable installments required")
        for money in (current_plan.down_payment, *current_plan.installments):
            if type(money) is not Money:
                raise InvalidPricingError("Typed payments required")
            Money(money.amount, money.currency)
    if (
        type(schedule.items) is not tuple
        or not 1 <= len(schedule.items) <= 25
        or type(schedule.first_payment_date) is not date
    ):
        raise InvalidPricingError("Typed immutable calendar required")
    if not isinstance(schedule.convention, BusinessDayConvention):
        raise InvalidPricingError("Typed business day convention required")
    for item in schedule.items:
        if type(item) is not ScheduledPayment:
            raise InvalidPricingError("Typed calendar items required")
        item.__post_init__()


class PricingValidator:
    def validate(
        self,
        resolution: PolicyResolution,
        discount: DiscountCalculation,
        plan: PaymentPlan,
        schedule: PaymentSchedule,
    ) -> FinancialAcceptance | PricingRejection:
        original = checked_resolution(resolution)
        if original.status is not PolicyResolutionStatus.SELECTED:
            return PricingRejection(PricingRejectionReason.RESOLUTION_NOT_SELECTED)
        validate_shape(discount, plan, schedule)
        # Provenance has precedence even when several calculated stages differ.
        for current in (discount, plan.discount, schedule.plan.discount):
            if current.provenance.resolution != original:
                return PricingRejection(PricingRejectionReason.PROVENANCE_MISMATCH)
        expected_discount = DiscountCalculator().requested(original, discount.nominal_pct)
        if isinstance(expected_discount, PricingRejection):
            return expected_discount
        if discount != expected_discount:
            return PricingRejection(PricingRejectionReason.DISCOUNT_MISMATCH)
        expected_plan = PaymentCalculator().calculate(
            expected_discount, plan.mode, len(plan.installments), plan.down_payment
        )
        if isinstance(expected_plan, PricingRejection):
            return expected_plan
        if plan != expected_plan:
            return PricingRejection(PricingRejectionReason.PAYMENT_MISMATCH)
        expected_schedule = PaymentScheduler().generate(expected_plan, schedule.first_payment_date)
        if isinstance(expected_schedule, PricingRejection):
            return expected_schedule
        if schedule != expected_schedule:
            return PricingRejection(PricingRejectionReason.SCHEDULE_MISMATCH)
        return FinancialAcceptance(expected_discount, expected_plan, expected_schedule)
