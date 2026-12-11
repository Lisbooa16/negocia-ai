"""Already calculated payments; construction validates structure, not policy eligibility."""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from modules.shared.domain.currency import Currency
from modules.shared.domain.decimals import exact_amount

from .exceptions import InvalidPolicyError


class PaymentMode(StrEnum):
    CASH = "CASH"
    INSTALLMENTS = "INSTALLMENTS"


def payment_amount(value: Decimal, *, positive: bool = False) -> Decimal:
    try:
        return exact_amount(value, positive=positive)
    except ValueError:
        raise InvalidPolicyError("Invalid decimal amount") from None


def cents(value: Decimal) -> int:
    """Convert an already canonicalized nonnegative Decimal without arithmetic context."""
    return int("".join(map(str, value.as_tuple().digits)))


@dataclass(frozen=True, slots=True)
class PaymentTerms:
    mode: PaymentMode
    total_amount: Decimal = field(repr=False)
    down_payment_amount: Decimal = field(repr=False)
    installments: tuple[Decimal, ...] = field(repr=False)
    currency: Currency

    def __post_init__(self) -> None:
        if not isinstance(self.mode, PaymentMode):
            raise InvalidPolicyError("Explicit payment mode required")
        if not isinstance(self.currency, Currency):
            raise InvalidPolicyError("BRL currency required")
        # Bound the collection before inspecting monetary values. No coercion or truncation.
        if type(self.installments) is not tuple or not 1 <= len(self.installments) <= 24:
            raise InvalidPolicyError("One to 24 payments in a tuple required")
        if self.mode is PaymentMode.CASH and len(self.installments) != 1:
            raise InvalidPolicyError("Cash requires one payment")
        if self.mode is PaymentMode.INSTALLMENTS and len(self.installments) < 2:
            raise InvalidPolicyError("Installments require at least two payments")
        object.__setattr__(self, "total_amount", payment_amount(self.total_amount, positive=True))
        object.__setattr__(self, "down_payment_amount", payment_amount(self.down_payment_amount))
        object.__setattr__(
            self, "installments", tuple(payment_amount(v, positive=True) for v in self.installments)
        )
