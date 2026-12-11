from decimal import Decimal

from modules.policy.domain.policy_terms import PolicyTerms
from modules.shared.domain.currency import Currency


def terms(**changes):
    data = dict(
        discount_min_pct=Decimal("0"),
        discount_initial_pct=Decimal("10"),
        discount_max_pct=Decimal("50"),
        max_installments=24,
        min_installment_amount=Decimal("50"),
        min_down_payment_pct=Decimal("10"),
        first_payment_max_days=15,
        offer_expiry_hours=48,
        currency=Currency.BRL,
    )
    return PolicyTerms(**(data | changes))
