"""Exact BRL values; conversion to payable cents is an explicit boundary."""

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Context, Decimal, localcontext

from .currency import Currency
from .decimals import CENT, MAX_AMOUNT
from .exact_arithmetic import exact_difference


def _payable_amount(value: Decimal, rounding: str) -> Decimal:
    if rounding not in (ROUND_HALF_UP, ROUND_CEILING):
        raise ValueError("Unsupported monetary rounding")
    with localcontext(
        Context(
            prec=20,
            rounding=rounding,
            Emin=-999999,
            Emax=999999,
            capitals=1,
            clamp=0,
            flags=[],
            traps=[],
        )
    ):
        return value.quantize(CENT)


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal = field(repr=False)
    currency: Currency

    def __post_init__(self) -> None:
        if not isinstance(self.currency, Currency) or self.currency is not Currency.BRL:
            raise ValueError("BRL currency required")
        if not isinstance(self.amount, Decimal) or not self.amount.is_finite():
            raise ValueError("Finite Decimal required")
        if self.amount < 0 or self.amount > MAX_AMOUNT:
            raise ValueError("Invalid monetary range")
        if self.amount == 0:
            object.__setattr__(self, "amount", self.amount.copy_abs())

    def to_payable(self, *, rounding: str = ROUND_HALF_UP) -> "MonetaryConversion":
        Money(self.amount, self.currency)
        payable = Money(_payable_amount(self.amount, rounding), self.currency)
        return MonetaryConversion(
            self, payable, exact_difference(payable.amount, self.amount), rounding
        )

    @property
    def cents(self) -> int:
        """Exact conversion only: fractional cents are never silently rounded."""
        Money(self.amount, self.currency)
        parts = self.amount.as_tuple()
        assert isinstance(parts.exponent, int)
        digits = parts.digits
        if self.amount == 0:
            return 0
        if parts.exponent < -2:
            places = -2 - parts.exponent
            if places >= len(digits) or any(digits[-places:]):
                raise ValueError("Amount is not exactly representable in cents")
            digits = digits[:-places]
        result = 0
        for digit in digits:
            result = result * 10 + digit
        for _ in range(max(0, parts.exponent + 2)):
            result *= 10
        return result

    @classmethod
    def from_cents(cls, value: int, currency: Currency = Currency.BRL) -> "Money":
        if type(value) is not int or not 0 <= value <= 999999999999999999:
            raise ValueError("Invalid monetary cents")
        return cls(Decimal(f"{value // 100}.{value % 100:02d}"), currency)


@dataclass(frozen=True, slots=True)
class MonetaryConversion:
    exact: Money = field(repr=False)
    payable: Money = field(repr=False)
    adjustment: Decimal = field(repr=False)
    rounding: str = ROUND_HALF_UP

    def __post_init__(self) -> None:
        for money in (self.exact, self.payable):
            if type(money) is not Money:
                raise ValueError("Typed monetary conversion required")
            Money(money.amount, money.currency)
        if (
            self.exact.currency is not self.payable.currency
            or self.payable.amount.as_tuple().exponent != -2
            or not isinstance(self.adjustment, Decimal)
            or not self.adjustment.is_finite()
        ):
            raise ValueError("Invalid monetary conversion")
        if self.payable.amount != _payable_amount(
            self.exact.amount, self.rounding
        ) or self.adjustment != exact_difference(self.payable.amount, self.exact.amount):
            raise ValueError("Inconsistent monetary conversion")
