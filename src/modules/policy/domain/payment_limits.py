"""Payment eligibility only: acceptance never authorizes an offer."""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from .discount_limits import percentage
from .exceptions import InvalidPolicyError
from .payment_terms import PaymentMode, PaymentTerms, cents, payment_amount
from .validation import integer


class PaymentRejectionReason(StrEnum):
    INVALID_PAYMENT_TERMS = "INVALID_PAYMENT_TERMS"
    INSTALLMENTS_NOT_ALLOWED = "INSTALLMENTS_NOT_ALLOWED"
    INSTALLMENT_LIMIT_EXCEEDED = "INSTALLMENT_LIMIT_EXCEEDED"
    INSTALLMENT_BELOW_MINIMUM = "INSTALLMENT_BELOW_MINIMUM"
    INVALID_DOWN_PAYMENT = "INVALID_DOWN_PAYMENT"
    DOWN_PAYMENT_BELOW_MINIMUM = "DOWN_PAYMENT_BELOW_MINIMUM"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    INVALID_FIRST_PAYMENT_DAYS = "INVALID_FIRST_PAYMENT_DAYS"
    FIRST_PAYMENT_DEADLINE_EXCEEDED = "FIRST_PAYMENT_DEADLINE_EXCEEDED"
    INVALID_OFFER_EXPIRY = "INVALID_OFFER_EXPIRY"
    OFFER_EXPIRY_LIMIT_EXCEEDED = "OFFER_EXPIRY_LIMIT_EXCEEDED"


@dataclass(frozen=True, slots=True)
class PaymentDecision:
    accepted: bool
    reason: PaymentRejectionReason | None

    def __post_init__(self) -> None:
        if type(self.accepted) is not bool:
            raise InvalidPolicyError("Boolean decision required")
        if self.accepted:
            if self.reason is not None:
                raise InvalidPolicyError("Accepted decision cannot have a rejection reason")
        elif not isinstance(self.reason, PaymentRejectionReason):
            raise InvalidPolicyError("Controlled rejection reason required")


def decision(reason: PaymentRejectionReason | None = None) -> PaymentDecision:
    return PaymentDecision(reason is None, reason)


@dataclass(frozen=True, slots=True)
class PaymentLimits:
    max_installments: int
    min_installment_amount: Decimal = field(repr=False)
    min_down_payment_pct: Decimal = field(repr=False)
    first_payment_max_days: int
    offer_expiry_hours: int

    def __post_init__(self) -> None:
        integer(self.max_installments, 1, 24)
        integer(self.first_payment_max_days, 0, 365)
        integer(self.offer_expiry_hours, 1, 168)
        object.__setattr__(
            self,
            "min_installment_amount",
            payment_amount(self.min_installment_amount, positive=True),
        )
        object.__setattr__(self, "min_down_payment_pct", percentage(self.min_down_payment_pct))
        if self.max_installments == 1 and self.min_down_payment_pct != 0:
            raise InvalidPolicyError("Single payment cannot require down payment")

    def evaluate(self, requested: object) -> PaymentDecision:
        """Precedence: structure, mode/count, entry, minimum installment, exact sum.

        Deadlines are independent checks; callers must combine all relevant decisions.
        """
        reason = PaymentRejectionReason
        if not isinstance(requested, PaymentTerms):
            return decision(reason.INVALID_PAYMENT_TERMS)
        # Revalidate at the boundary, including objects supplied by untrusted adapters.
        try:
            terms = PaymentTerms(
                requested.mode,
                requested.total_amount,
                requested.down_payment_amount,
                requested.installments,
                requested.currency,
            )
        except InvalidPolicyError:
            return decision(reason.INVALID_PAYMENT_TERMS)
        total = cents(terms.total_amount)
        entry = cents(terms.down_payment_amount)
        if terms.mode is PaymentMode.CASH:
            if entry != 0:
                return decision(reason.INVALID_DOWN_PAYMENT)
        else:
            if self.max_installments == 1:
                return decision(reason.INSTALLMENTS_NOT_ALLOWED)
            if len(terms.installments) > self.max_installments:
                return decision(reason.INSTALLMENT_LIMIT_EXCEEDED)
            if entry >= total:
                return decision(reason.INVALID_DOWN_PAYMENT)
            if entry * 10000 < total * cents(self.min_down_payment_pct):
                return decision(reason.DOWN_PAYMENT_BELOW_MINIMUM)
            if any(
                cents(value) < cents(self.min_installment_amount) for value in terms.installments
            ):
                return decision(reason.INSTALLMENT_BELOW_MINIMUM)
        if entry + sum(cents(value) for value in terms.installments) != total:
            return decision(reason.TOTAL_MISMATCH)
        return decision()

    def evaluate_first_payment_days(self, days: object) -> PaymentDecision:
        if type(days) is not int or days < 0:
            return decision(PaymentRejectionReason.INVALID_FIRST_PAYMENT_DAYS)
        if days > self.first_payment_max_days:
            return decision(PaymentRejectionReason.FIRST_PAYMENT_DEADLINE_EXCEEDED)
        return decision()

    def evaluate_offer_expiry_hours(self, hours: object) -> PaymentDecision:
        if type(hours) is not int or hours < 1:
            return decision(PaymentRejectionReason.INVALID_OFFER_EXPIRY)
        if hours > self.offer_expiry_hours:
            return decision(PaymentRejectionReason.OFFER_EXPIRY_LIMIT_EXCEEDED)
        return decision()
