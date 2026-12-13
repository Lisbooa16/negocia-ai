from decimal import Decimal
from time import perf_counter

import pytest

from modules.negotiation.domain.counteroffers import CounterBudget, counteroffer
from modules.negotiation.domain.session import NegotiationError
from tests.unit.negotiation.helpers import resolution


def test_required_5000_example():
    source = resolution(
        "5000",
        discount_min_pct=Decimal("0"),
        discount_initial_pct=Decimal("60"),
        discount_max_pct=Decimal("60"),
        max_installments=12,
        min_down_payment_pct=Decimal("0"),
    )
    start = perf_counter()
    result = counteroffer(source, CounterBudget(Decimal("200"), Decimal("0")))
    elapsed = perf_counter() - start
    assert result.option.discount.nominal_pct == Decimal("52")
    assert tuple(p.amount for p in result.option.plan.installments) == (Decimal("200"),) * 12
    assert result.option.plan.down_payment.amount == 0
    assert result.discounts_checked == 5201
    assert result.pairs_checked <= 10000 * 24
    print(
        f"counter benchmark: {elapsed:.6f}s; {result.discounts_checked} discounts; {result.pairs_checked} pairs"
    )


@pytest.mark.parametrize(
    "monthly,entry", [("0", "0"), ("1.001", "0"), ("1", "-1"), ("NaN", "0"), ("Infinity", "0")]
)
def test_invalid_budget_rejected(monthly, entry):
    with pytest.raises(NegotiationError, match="invalid_budget"):
        CounterBudget(Decimal(monthly), Decimal(entry))


def test_precedence_matches_small_exhaustive_reference():
    from modules.negotiation.domain.discount_calculator import DiscountCalculator
    from modules.negotiation.domain.offers import build_option
    from modules.negotiation.domain.pricing_validator import FinancialAcceptance
    from modules.policy.domain.payment_terms import PaymentMode
    from modules.shared.domain.money import Money

    source = resolution(
        "1",
        discount_min_pct=Decimal("0"),
        discount_initial_pct=Decimal("0.01"),
        discount_max_pct=Decimal("0.02"),
        max_installments=4,
        min_installment_amount=Decimal("0.01"),
        min_down_payment_pct=Decimal("0"),
    )
    budget = CounterBudget(Decimal("0.30"), Decimal("0.20"))
    actual = counteroffer(source, budget)
    candidates = []
    for point in range(3):
        discount = DiscountCalculator().requested(source, Money.from_cents(point).amount)
        for count in range(2, 5):
            for entry in range(21):
                option = build_option(
                    source,
                    discount,
                    PaymentMode.INSTALLMENTS,
                    count,
                    source.context.business_date,
                    Money.from_cents(entry),
                )
                if isinstance(option, FinancialAcceptance) and all(
                    p.amount <= budget.monthly for p in option.plan.installments
                ):
                    candidates.append((point, count, entry, option))
    assert actual.option == min(candidates, key=lambda x: x[:3])[3]


@pytest.mark.parametrize("balance", ["0.01", "14.60", "9999999999999999.99"])
def test_exact_grid_matches_existing_calculator_at_rounding_boundaries(balance):
    from modules.negotiation.domain.discount_calculator import DiscountCalculator

    source = resolution(
        balance,
        discount_min_pct=Decimal("91.35"),
        discount_initial_pct=Decimal("91.37"),
        discount_max_pct=Decimal("91.45"),
    )
    calculator = DiscountCalculator()
    quotes = list(calculator.exact_grid(source))
    assert len(quotes) == 11
    for percentage, net in quotes:
        calculation = calculator.requested(source, percentage)
        assert calculation.net == net
        assert calculation.net.to_payable() == net.to_payable()


def test_worst_case_grid_is_bounded_without_financial_dto_per_pair():
    source = resolution(
        "9999999999999999.99",
        discount_min_pct=Decimal("0"),
        discount_initial_pct=Decimal("0"),
        discount_max_pct=Decimal("99.99"),
        max_installments=24,
        min_installment_amount=Decimal("0.01"),
        min_down_payment_pct=Decimal("0"),
    )
    start = perf_counter()
    result = counteroffer(source, CounterBudget(Decimal("0.01"), Decimal("0")))
    elapsed = perf_counter() - start
    assert result.option is None
    assert result.discounts_checked == 10000
    assert result.pairs_checked == 10000 * 23
    print(
        f"counter worst case: {elapsed:.6f}s; {result.discounts_checked} discounts; {result.pairs_checked} pairs"
    )
