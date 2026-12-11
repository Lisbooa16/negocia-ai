"""Exact Decimal arithmetic through integer coefficients, independent of contexts."""

from decimal import Decimal


def coefficient(value: Decimal) -> tuple[int, int]:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("Finite Decimal required")
    parts = value.as_tuple()
    assert isinstance(parts.exponent, int)
    result = 0
    for digit in parts.digits:
        result = result * 10 + digit
    return (-result if parts.sign else result), parts.exponent


def decimal_value(value: int, exponent: int) -> Decimal:
    parts = Decimal(value).as_tuple()
    return Decimal((parts.sign, parts.digits, exponent))


def exact_difference(left: Decimal, right: Decimal) -> Decimal:
    a, ae = coefficient(left)
    b, be = coefficient(right)
    if not a:
        return right.copy_negate() if b else right.copy_abs()
    if not b:
        return left
    exponent = min(ae, be)
    return decimal_value(a * 10 ** (ae - exponent) - b * 10 ** (be - exponent), exponent)


def basis_point_amount(value: Decimal, basis_points: int) -> Decimal:
    if type(basis_points) is not int or not 0 <= basis_points <= 10000:
        raise ValueError("Invalid basis points")
    amount, exponent = coefficient(value)
    return decimal_value(amount * basis_points, exponent - 4)
