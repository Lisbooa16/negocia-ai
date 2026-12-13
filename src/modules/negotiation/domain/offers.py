"""Compose existing pricing services, without a second set of financial rules."""

from dataclasses import dataclass
from datetime import date

from modules.policy.domain.payment_terms import PaymentMode
from modules.policy.domain.policy_resolution import PolicyResolution
from modules.shared.domain.money import Money

from .contracts import PricingRejection, checked_resolution
from .discount_calculator import DiscountCalculation, DiscountCalculator
from .payment_calculator import PaymentCalculator
from .payment_schedule import PaymentScheduler
from .pricing_validator import FinancialAcceptance, PricingValidator


@dataclass(frozen=True, slots=True)
class InitialAlternatives:
    options: tuple[FinancialAcceptance, ...]
    omitted: tuple[str, ...]


def build_option(
    resolution: PolicyResolution,
    discount: DiscountCalculation,
    mode: PaymentMode,
    count: int,
    first_date: date,
    down_payment: Money | None = None,
) -> FinancialAcceptance | PricingRejection:
    plan = PaymentCalculator().calculate(discount, mode, count, down_payment)
    if isinstance(plan, PricingRejection):
        return plan
    schedule = PaymentScheduler().generate(plan, first_date)
    if isinstance(schedule, PricingRejection):
        return schedule
    return PricingValidator().validate(resolution, discount, plan, schedule)


def initial_alternatives(
    resolution: PolicyResolution, first_date: date | None = None
) -> InitialAlternatives:
    source = checked_resolution(resolution)
    assert source.selected is not None and source.context is not None
    discount = DiscountCalculator().initial(source)
    if isinstance(discount, PricingRejection):
        return InitialAlternatives((), (str(discount.reason),))
    first = first_date or source.context.business_date
    options = []
    omitted = []
    cash = build_option(source, discount, PaymentMode.CASH, 1, first)
    if isinstance(cash, FinancialAcceptance):
        options.append(cash)
    else:
        omitted.append(str(cash.reason))
    for count in range(source.selected.policy_version.terms.max_installments, 1, -1):
        installment = build_option(source, discount, PaymentMode.INSTALLMENTS, count, first)
        if isinstance(installment, FinancialAcceptance):
            options.append(installment)
            break
    else:
        omitted.append("NO_FEASIBLE_INSTALLMENTS")
    return InitialAlternatives(tuple(options), tuple(omitted))
