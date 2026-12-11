"""Strict BRL values; calculated amounts require explicit rounding."""

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Context, Decimal, localcontext

from .currency import Currency
from .decimals import CENT, MAX_AMOUNT, exact_amount


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal = field(repr=False)
    currency: Currency

    def __post_init__(self) -> None:
        if not isinstance(self.currency, Currency) or self.currency is not Currency.BRL:
            raise ValueError("BRL currency required")
        value = exact_amount(self.amount)
        object.__setattr__(self, "amount", Decimal("0.00") if value == 0 else value)

    @classmethod
    def from_calculated(
        cls, amount: Decimal, currency: Currency, *, rounding: str = ROUND_HALF_UP
    ) -> "Money":
        if not isinstance(currency, Currency) or currency is not Currency.BRL:
            raise ValueError("BRL currency required")
        if rounding not in (ROUND_HALF_UP, ROUND_CEILING):
            raise ValueError("Unsupported monetary rounding")
        if not isinstance(amount, Decimal) or not amount.is_finite():
            raise ValueError("Finite Decimal required")
        if amount < 0 or amount > MAX_AMOUNT:
            raise ValueError("Invalid monetary range")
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
            value = amount.quantize(CENT)
        return cls(value, currency)

    @property
    def cents(self) -> int:
        return int("".join(map(str, self.amount.as_tuple().digits)))

    @classmethod
    def from_cents(cls, value: int, currency: Currency = Currency.BRL) -> "Money":
        if type(value) is not int or not 0 <= value <= 999999999999999999:
            raise ValueError("Invalid monetary cents")
        return cls(Decimal(f"{value // 100}.{value % 100:02d}"), currency)
