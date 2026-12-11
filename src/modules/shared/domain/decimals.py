"""Pure exact-cent validation; callers translate ValueError to domain errors."""

from decimal import Context, Decimal, InvalidOperation, localcontext

MAX_AMOUNT = Decimal("9999999999999999.99")
CENT = Decimal("0.01")


def exact_amount(value: Decimal, *, positive: bool = False) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("Finite Decimal required")
    if value < 0 or value > MAX_AMOUNT or (positive and value == 0):
        raise ValueError("Invalid monetary range")
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise ValueError("Invalid monetary scale")
    try:
        with localcontext(
            Context(
                prec=20,
                rounding="ROUND_HALF_UP",
                Emin=-999999,
                Emax=999999,
                capitals=1,
                clamp=0,
                flags=[],
                traps=[],
            )
        ):
            return value.quantize(CENT)
    except InvalidOperation:
        raise ValueError("Invalid monetary amount") from None
