from dataclasses import dataclass
from decimal import Decimal

from modules.shared.domain.currency import Currency
from modules.shared.domain.decimals import exact_amount

from .exceptions import InvalidPolicyError
from .validation import integer


def amount(value: Decimal, *, percentage: bool = False) -> Decimal:
    try:
        result = exact_amount(value, positive=not percentage)
    except ValueError:
        raise InvalidPolicyError("Invalid decimal amount") from None
    if percentage and result > Decimal("99.99"):
        raise InvalidPolicyError("Percentage exceeds 99.99")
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
        for name in (
            "discount_min_pct",
            "discount_initial_pct",
            "discount_max_pct",
            "min_down_payment_pct",
        ):
            object.__setattr__(self, name, amount(getattr(self, name), percentage=True))
        object.__setattr__(self, "min_installment_amount", amount(self.min_installment_amount))
        integer(self.max_installments, 1, 24)
        integer(self.first_payment_max_days, 0, 365)
        integer(self.offer_expiry_hours, 1, 168)
        if not self.discount_min_pct <= self.discount_initial_pct <= self.discount_max_pct:
            raise InvalidPolicyError("Invalid discount order")
        if self.max_installments == 1 and self.min_down_payment_pct != 0:
            raise InvalidPolicyError("Single payment cannot require down payment")
        if not isinstance(self.currency, Currency):
            raise InvalidPolicyError("BRL currency required")
