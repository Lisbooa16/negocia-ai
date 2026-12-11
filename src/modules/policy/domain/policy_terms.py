from dataclasses import dataclass
from decimal import Decimal

from modules.shared.domain.currency import Currency
from modules.shared.domain.decimals import exact_amount

from .discount_limits import DiscountLimits
from .discount_limits import percentage as exact_percentage
from .exceptions import InvalidPolicyError
from .payment_limits import PaymentLimits


def amount(value: Decimal, *, percentage: bool = False) -> Decimal:
    if percentage:
        return exact_percentage(value)
    try:
        result = exact_amount(value, positive=True)
    except ValueError:
        raise InvalidPolicyError("Invalid decimal amount") from None
    return result


@dataclass(frozen=True, slots=True)
class PolicyTerms:
    discount_min_pct: Decimal
    discount_initial_pct: Decimal
    discount_max_pct: Decimal
    max_installments: int
    min_installment_amount: Decimal
    min_down_payment_pct: Decimal
    first_payment_max_days: int
    offer_expiry_hours: int
    currency: Currency

    def __post_init__(self) -> None:
        limits = self.discount_limits
        object.__setattr__(self, "discount_min_pct", limits.minimum_pct)
        object.__setattr__(self, "discount_initial_pct", limits.initial_pct)
        object.__setattr__(self, "discount_max_pct", limits.maximum_pct)
        payments = self.payment_limits
        object.__setattr__(self, "min_down_payment_pct", payments.min_down_payment_pct)
        object.__setattr__(self, "min_installment_amount", payments.min_installment_amount)
        if not isinstance(self.currency, Currency):
            raise InvalidPolicyError("BRL currency required")

    @property
    def discount_limits(self) -> DiscountLimits:
        return DiscountLimits(
            self.discount_min_pct, self.discount_initial_pct, self.discount_max_pct
        )

    @property
    def payment_limits(self) -> PaymentLimits:
        return PaymentLimits(
            self.max_installments,
            self.min_installment_amount,
            self.min_down_payment_pct,
            self.first_payment_max_days,
            self.offer_expiry_hours,
        )
