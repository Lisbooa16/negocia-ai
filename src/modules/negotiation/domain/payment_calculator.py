"""Interest-free payments with deterministic residual cents."""

from dataclasses import dataclass, field

from modules.policy.domain.payment_limits import PaymentRejectionReason
from modules.policy.domain.payment_terms import PaymentMode, PaymentTerms
from modules.shared.domain.money import Money

from .contracts import InvalidPricingError, PricingRejection, PricingRejectionReason
from .discount_calculator import DiscountCalculation, checked_discount


@dataclass(frozen=True, slots=True)
class PaymentPlan:
    discount: DiscountCalculation = field(repr=False)
    mode: PaymentMode
    down_payment: Money = field(repr=False)
    installments: tuple[Money, ...] = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.discount) is not DiscountCalculation:
            raise InvalidPricingError("Accepted discount required")
        if (
            type(self.down_payment) is not Money
            or type(self.installments) is not tuple
            or not 1 <= len(self.installments) <= 24
        ):
            raise InvalidPricingError("Typed immutable payments required")
        for payment in (self.down_payment, *self.installments):
            if type(payment) is not Money:
                raise InvalidPricingError("Typed monetary payment required")
            Money(payment.amount, payment.currency)
        self.terms.__post_init__()
        if self.down_payment.cents + sum(p.cents for p in self.installments) != self.total.cents:
            raise InvalidPricingError("Inconsistent payment identity")

    @property
    def total(self) -> Money:
        return self.discount.net

    @property
    def terms(self) -> PaymentTerms:
        return PaymentTerms(
            self.mode,
            self.total.amount,
            self.down_payment.amount,
            tuple(p.amount for p in self.installments),
            self.total.currency,
        )


class PaymentCalculator:
    def calculate(
        self,
        discount: DiscountCalculation,
        mode: PaymentMode,
        installment_count: int,
        down_payment: Money | None = None,
    ) -> PaymentPlan | PricingRejection:
        source = checked_discount(discount)
        resolution = source.provenance.resolution
        assert resolution.selected is not None
        limits = resolution.selected.policy_version.terms.payment_limits
        if not isinstance(mode, PaymentMode):
            return PricingRejection(PricingRejectionReason.INVALID_PAYMENT_MODE)
        if type(installment_count) is not int or not 1 <= installment_count <= 24:
            return PricingRejection(PricingRejectionReason.INVALID_INSTALLMENT_COUNT)
        if mode is PaymentMode.CASH:
            if installment_count != 1:
                return PricingRejection(PricingRejectionReason.INVALID_INSTALLMENT_COUNT)
        else:
            if installment_count < 2:
                return PricingRejection(PricingRejectionReason.INVALID_INSTALLMENT_COUNT)
            if limits.max_installments == 1:
                return PricingRejection(PaymentRejectionReason.INSTALLMENTS_NOT_ALLOWED)
            if installment_count > limits.max_installments:
                return PricingRejection(PaymentRejectionReason.INSTALLMENT_LIMIT_EXCEEDED)
        if down_payment is not None:
            if type(down_payment) is not Money:
                return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
            Money(down_payment.amount, down_payment.currency)
        minimum = (
            0
            if mode is PaymentMode.CASH
            else (
                source.net.cents * Money(limits.min_down_payment_pct, source.net.currency).cents
                + 9999
            )
            // 10000
        )
        entry = Money.from_cents(minimum) if down_payment is None else down_payment
        if mode is PaymentMode.CASH:
            if entry.cents != 0:
                return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
        elif entry.cents >= source.net.cents:
            return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
        elif entry.cents < minimum:
            return PricingRejection(PaymentRejectionReason.DOWN_PAYMENT_BELOW_MINIMUM)
        quotient, remainder = divmod(source.net.cents - entry.cents, installment_count)
        if quotient <= 0:
            return PricingRejection(PricingRejectionReason.INSUFFICIENT_RESIDUAL)
        installments = tuple(
            Money.from_cents(quotient + (i < remainder)) for i in range(installment_count)
        )
        plan = PaymentPlan(source, mode, entry, installments)
        decision = limits.evaluate(plan.terms)
        if not decision.accepted:
            assert decision.reason is not None
            return PricingRejection(decision.reason)
        return plan


def checked_plan(plan: PaymentPlan) -> PaymentPlan:
    if type(plan) is not PaymentPlan:
        raise InvalidPricingError("Accepted payment plan required")
    plan.__post_init__()
    expected = PaymentCalculator().calculate(
        plan.discount, plan.mode, len(plan.installments), plan.down_payment
    )
    if not isinstance(expected, PaymentPlan) or expected != plan:
        raise InvalidPricingError("Inconsistent payment plan")
    return expected
