"""Exact cent validation shared by financial application operations."""

from decimal import Context, Decimal, InvalidOperation, localcontext
from enum import StrEnum

from .exceptions import InvalidFinancialError

MAX_AMOUNT = Decimal("9999999999999999.99")
CENT = Decimal("0.01")


class Currency(StrEnum):
    BRL = "BRL"


def monetary_amount(value: Decimal, *, positive: bool = False) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise InvalidFinancialError("Finite Decimal required")
    if value < 0 or value > MAX_AMOUNT or (positive and value == 0):
        raise InvalidFinancialError("Invalid monetary range")
    # Validate supplied scale before canonicalization; never silently discard digits.
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2:
        raise InvalidFinancialError("Invalid monetary scale")
    try:
        with localcontext(Context(prec=20)):
            return value.quantize(CENT)
    except InvalidOperation:
        raise InvalidFinancialError("Invalid monetary amount") from None
