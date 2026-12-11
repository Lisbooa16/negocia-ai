"""Compatibility exports for the debts exact-cent contract."""

from decimal import Decimal

from modules.shared.domain.currency import Currency as Currency
from modules.shared.domain.decimals import CENT as CENT
from modules.shared.domain.decimals import MAX_AMOUNT as MAX_AMOUNT
from modules.shared.domain.decimals import exact_amount

from .exceptions import InvalidFinancialError


def monetary_amount(value: Decimal, *, positive: bool = False) -> Decimal:
    try:
        return exact_amount(value, positive=positive)
    except ValueError as exc:
        raise InvalidFinancialError(str(exc)) from None
