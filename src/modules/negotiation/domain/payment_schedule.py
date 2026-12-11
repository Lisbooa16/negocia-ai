"""Monthly dates anchored to the original day, with NO_ADJUSTMENT."""

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from modules.policy.domain.payment_terms import PaymentMode
from modules.shared.domain.money import Money

from .contracts import InvalidPricingError, PricingRejection, PricingRejectionReason
from .payment_calculator import PaymentPlan, checked_plan


class PaymentKind(StrEnum):
    CASH = "CASH"
    DOWN_PAYMENT = "DOWN_PAYMENT"
    INSTALLMENT = "INSTALLMENT"


class BusinessDayConvention(StrEnum):
    NO_ADJUSTMENT = "NO_ADJUSTMENT"


@dataclass(frozen=True, slots=True)
class ScheduledPayment:
    kind: PaymentKind
    installment_index: int | None
    amount: Money = field(repr=False)
    due_date: date

    def __post_init__(self) -> None:
        if not isinstance(self.kind, PaymentKind) or type(self.due_date) is not date:
            raise InvalidPricingError("Typed scheduled payment required")
        if type(self.amount) is not Money:
            raise InvalidPricingError("Typed payment amount required")
        Money(self.amount.amount, self.amount.currency)
        if self.amount.cents <= 0:
            raise InvalidPricingError("Positive scheduled payment required")
        if self.kind is PaymentKind.INSTALLMENT:
            if type(self.installment_index) is not int or not 1 <= self.installment_index <= 24:
                raise InvalidPricingError("Valid installment index required")
        elif self.installment_index is not None:
            raise InvalidPricingError("Unexpected installment index")


@dataclass(frozen=True, slots=True)
class PaymentSchedule:
    plan: PaymentPlan = field(repr=False)
    first_payment_date: date
    items: tuple[ScheduledPayment, ...] = field(repr=False)
    convention: BusinessDayConvention = BusinessDayConvention.NO_ADJUSTMENT

    def __post_init__(self) -> None:
        if type(self.plan) is not PaymentPlan or type(self.first_payment_date) is not date:
            raise InvalidPricingError("Typed calendar source required")
        if self.convention is not BusinessDayConvention.NO_ADJUSTMENT:
            raise InvalidPricingError("Unsupported business day convention")
        if type(self.items) is not tuple or not 1 <= len(self.items) <= 25:
            raise InvalidPricingError("Immutable scheduled payments required")
        previous = None
        for item in self.items:
            if type(item) is not ScheduledPayment:
                raise InvalidPricingError("Typed scheduled payment required")
            item.__post_init__()
            if previous is not None and item.due_date <= previous:
                raise InvalidPricingError("Strictly increasing due dates required")
            previous = item.due_date
        if self.items[0].due_date != self.first_payment_date:
            raise InvalidPricingError("Inconsistent first payment date")
        if sum(item.amount.cents for item in self.items) != self.plan.total.cents:
            raise InvalidPricingError("Inconsistent schedule identity")


def anchored_month(first: date, offset: int) -> date:
    month_index = first.year * 12 + first.month - 1 + offset
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    if not 1 <= year <= 9999:
        raise OverflowError("Calendar range exceeded")
    return date(year, month, min(first.day, monthrange(year, month)[1]))


class PaymentScheduler:
    def generate(
        self, plan: PaymentPlan, first_payment_date: date
    ) -> PaymentSchedule | PricingRejection:
        source = checked_plan(plan)
        resolution = source.discount.provenance.resolution
        assert resolution.context is not None and resolution.selected is not None
        if type(first_payment_date) is not date:
            return PricingRejection(PricingRejectionReason.INVALID_PAYMENT_DATE)
        limits = resolution.selected.policy_version.terms.payment_limits
        decision = limits.evaluate_first_payment_days(
            (first_payment_date - resolution.context.business_date).days
        )
        if not decision.accepted:
            assert decision.reason is not None
            return PricingRejection(decision.reason)
        items = []
        if source.mode is PaymentMode.CASH:
            items.append(ScheduledPayment(PaymentKind.CASH, None, source.total, first_payment_date))
        else:
            has_entry = source.down_payment.cents > 0
            if has_entry:
                items.append(
                    ScheduledPayment(
                        PaymentKind.DOWN_PAYMENT, None, source.down_payment, first_payment_date
                    )
                )
            try:
                for index, amount in enumerate(source.installments, start=1):
                    due = anchored_month(first_payment_date, index - 1 + int(has_entry))
                    items.append(ScheduledPayment(PaymentKind.INSTALLMENT, index, amount, due))
            except OverflowError:
                return PricingRejection(PricingRejectionReason.DATE_OVERFLOW)
        return PaymentSchedule(source, first_payment_date, tuple(items))
