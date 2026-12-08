from decimal import Decimal


def test_decimal_arithmetic():
    """Pure Python example, without inventing negotiation business rules."""
    assert Decimal("0.10") + Decimal("0.20") == Decimal("0.30")
