from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, Decimal

from modules.policy.domain.payment_terms import PaymentMode
from modules.policy.domain.policy_resolution import PolicyResolution
from modules.shared.domain.currency import Currency
from modules.shared.domain.decimals import exact_amount
from modules.shared.domain.exact_arithmetic import basis_point_amount
from modules.shared.domain.money import Money

from .contracts import PricingRejection, checked_resolution
from .discount_calculator import DiscountCalculator
from .offers import build_option
from .pricing_validator import FinancialAcceptance
from .session import NegotiationError


@dataclass(frozen=True, slots=True)
class CounterBudget:
    monthly: Decimal = field(repr=False)
    down_payment: Decimal = field(repr=False)

    def __post_init__(self) -> None:
        try:
            exact_amount(self.monthly, positive=True)
            exact_amount(self.down_payment)
        except ValueError:
            raise NegotiationError("invalid_budget", 400) from None


@dataclass(frozen=True, slots=True)
class CounterSearch:
    option: FinancialAcceptance | None = field(repr=False)
    discounts_checked: int
    pairs_checked: int


def counteroffer(
    resolution: PolicyResolution, budget: CounterBudget, first_date: date | None = None
) -> CounterSearch:
    source = checked_resolution(resolution)
    budget.__post_init__()
    assert source.selected is not None and source.context is not None
    terms = source.selected.policy_version.terms
    monthly, maximum_entry = (
        Money(budget.monthly, Currency.BRL).cents,
        Money(budget.down_payment, Currency.BRL).cents,
    )
    minimum_payment = Money(terms.min_installment_amount, Currency.BRL).cents
    if monthly < minimum_payment or terms.max_installments < 2:
        return CounterSearch(None, 0, 0)
    checked = pairs = 0
    # Existing contract is 0..99.99 inclusive: precisely 10,000 points. Never
    # discard a valid endpoint to satisfy an assumed 0..100 grid size.
    for points in range(
        Money(terms.discount_min_pct, Currency.BRL).cents,
        Money(terms.discount_max_pct, Currency.BRL).cents + 1,
    ):
        checked += 1
        discount = DiscountCalculator().requested(source, Money.from_cents(points).amount)
        if isinstance(discount, PricingRejection):
            continue
        payable = discount.net.to_payable().payable
        total = payable.cents
        if total <= 0:
            continue
        minimum_entry = (
            Money(
                basis_point_amount(
                    payable.amount, Money(terms.min_down_payment_pct, Currency.BRL).cents
                ),
                Currency.BRL,
            )
            .to_payable(rounding=ROUND_CEILING)
            .payable.cents
        )
        for count in range(2, terms.max_installments + 1):
            pairs += 1
            lower = max(minimum_entry, total - count * monthly, 0)
            upper = min(maximum_entry, total - count * minimum_payment, total - 1)
            if lower > upper:
                continue
            option = build_option(
                source,
                discount,
                PaymentMode.INSTALLMENTS,
                count,
                first_date or source.context.business_date,
                Money.from_cents(lower),
            )
            if isinstance(option, FinancialAcceptance):
                return CounterSearch(option, checked, pairs)
    return CounterSearch(None, checked, pairs)
