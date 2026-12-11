"""One explicit payable conversion, then interest-free deterministic cents."""

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal

from modules.policy.domain.payment_limits import PaymentRejectionReason
from modules.policy.domain.payment_terms import PaymentMode, PaymentTerms
from modules.shared.domain.exact_arithmetic import basis_point_amount, exact_difference
from modules.shared.domain.money import MonetaryConversion, Money

from .contracts import InvalidPricingError, PricingRejection, PricingRejectionReason
from .discount_calculator import DiscountCalculation, checked_discount


@dataclass(frozen=True, slots=True)
class PaymentPlan:
    discount: DiscountCalculation = field(repr=False)
    mode: PaymentMode
    down_payment: Money = field(repr=False)
    installments: tuple[Money, ...] = field(repr=False)
    conversion: MonetaryConversion = field(repr=False)
    payable_discount: Money = field(repr=False)
    minimum_down_payment: MonetaryConversion = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.discount) is not DiscountCalculation:
            raise InvalidPricingError("Accepted discount required")
        for conversion in (self.conversion, self.minimum_down_payment):
            if type(conversion) is not MonetaryConversion:
                raise InvalidPricingError("Typed monetary conversion required")
            conversion.__post_init__()
        if type(self.payable_discount) is not Money:
            raise InvalidPricingError("Typed payable discount required")
        Money(self.payable_discount.amount, self.payable_discount.currency)
        if (
            self.conversion.exact != self.discount.net
            or self.total.amount <= 0
            or self.payable_discount.amount
            != exact_difference(self.discount.base.amount, self.total.amount)
        ):
            raise InvalidPricingError("Inconsistent payable identity")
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
    def exact_total(self) -> Money:
        return self.discount.net

    @property
    def total(self) -> Money:
        return self.conversion.payable

    @property
    def conversion_adjustment(self) -> Decimal:
        return self.conversion.adjustment

    @property
    def minimum_down_payment_exact(self) -> Money:
        return self.minimum_down_payment.exact

    @property
    def minimum_down_payment_payable(self) -> Money:
        return self.minimum_down_payment.payable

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
        conversion = source.net.to_payable()
        total = conversion.payable
        if total.cents == 0:
            return PricingRejection(PricingRejectionReason.NON_POSITIVE_PAYABLE)
        minimum_exact = Money(
            Decimal("0")
            if mode is PaymentMode.CASH
            else basis_point_amount(
                total.amount, Money(limits.min_down_payment_pct, total.currency).cents
            ),
            total.currency,
        )
        minimum = minimum_exact.to_payable(rounding=ROUND_CEILING)
        if down_payment is None:
            entry = minimum.payable
        else:
            if type(down_payment) is not Money:
                return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
            try:
                entry = Money.from_cents(down_payment.cents)
            except ValueError:
                return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
        if mode is PaymentMode.CASH:
            if entry.cents != 0:
                return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
        elif entry.cents >= total.cents:
            return PricingRejection(PaymentRejectionReason.INVALID_DOWN_PAYMENT)
        elif entry.cents < minimum.payable.cents:
            return PricingRejection(PaymentRejectionReason.DOWN_PAYMENT_BELOW_MINIMUM)
        quotient, remainder = divmod(total.cents - entry.cents, installment_count)
        if quotient <= 0:
            return PricingRejection(PricingRejectionReason.INSUFFICIENT_RESIDUAL)
        installments = tuple(
            Money.from_cents(quotient + (i < remainder)) for i in range(installment_count)
        )
        plan = PaymentPlan(
            source,
            mode,
            entry,
            installments,
            conversion,
            Money(exact_difference(source.base.amount, total.amount), total.currency),
            minimum,
        )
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
