"""Exact nominal discounts from one selected policy and current balance."""

from dataclasses import dataclass, field
from decimal import Decimal

from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus
from modules.shared.domain.money import Money

from .contracts import (
    FinancialProvenance,
    InvalidPricingError,
    PricingRejection,
    PricingRejectionReason,
    checked_resolution,
)


@dataclass(frozen=True, slots=True)
class DiscountCalculation:
    provenance: FinancialProvenance = field(repr=False)
    base: Money = field(repr=False)
    discount: Money = field(repr=False)
    net: Money = field(repr=False)
    nominal_pct: Decimal = field(repr=False)

    def __post_init__(self) -> None:
        if type(self.provenance) is not FinancialProvenance:
            raise InvalidPricingError("Typed provenance required")
        for money in (self.base, self.discount, self.net):
            if type(money) is not Money:
                raise InvalidPricingError("Typed monetary result required")
            Money(money.amount, money.currency)
        if self.net.cents <= 0 or self.base.cents != self.discount.cents + self.net.cents:
            raise InvalidPricingError("Inconsistent discount identity")
        if not isinstance(self.nominal_pct, Decimal):
            raise InvalidPricingError("Typed nominal percentage required")


class DiscountCalculator:
    def initial(self, resolution: PolicyResolution) -> DiscountCalculation | PricingRejection:
        snapshot = checked_resolution(resolution)
        if snapshot.status is not PolicyResolutionStatus.SELECTED:
            return PricingRejection(PricingRejectionReason.RESOLUTION_NOT_SELECTED)
        assert snapshot.selected is not None
        return self.requested(
            snapshot, snapshot.selected.policy_version.terms.discount_limits.initial_pct
        )

    def requested(
        self, resolution: PolicyResolution, percentage: object
    ) -> DiscountCalculation | PricingRejection:
        snapshot = checked_resolution(resolution)
        if snapshot.status is not PolicyResolutionStatus.SELECTED:
            return PricingRejection(PricingRejectionReason.RESOLUTION_NOT_SELECTED)
        assert snapshot.selected is not None and snapshot.context is not None
        decision = snapshot.selected.policy_version.terms.discount_limits.evaluate(percentage)
        if not decision.accepted:
            assert decision.reason is not None
            return PricingRejection(decision.reason)
        assert decision.percentage is not None
        base = Money(snapshot.context.outstanding_amount, snapshot.context.currency)
        basis_points = Money(decision.percentage, base.currency).cents
        # Round net exactly once: quotient plus half-up remainder. No Decimal
        # multiplication, context, double rounding or independently rounded discount.
        quotient, remainder = divmod(base.cents * (10000 - basis_points), 10000)
        net_cents = quotient + (remainder >= 5000)
        if net_cents == 0:
            return PricingRejection(PricingRejectionReason.NON_POSITIVE_NET)
        return DiscountCalculation(
            FinancialProvenance(snapshot),
            base,
            Money.from_cents(base.cents - net_cents),
            Money.from_cents(net_cents),
            decision.percentage,
        )


def checked_discount(result: DiscountCalculation) -> DiscountCalculation:
    if type(result) is not DiscountCalculation:
        raise InvalidPricingError("Accepted discount required")
    result.__post_init__()
    snapshot = checked_resolution(result.provenance.resolution)
    expected = DiscountCalculator().requested(snapshot, result.nominal_pct)
    if not isinstance(expected, DiscountCalculation) or expected != result:
        raise InvalidPricingError("Inconsistent calculated discount")
    return expected
