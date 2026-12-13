"""Exact nominal discounts from one selected policy and current balance."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal

from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus
from modules.shared.domain.exact_arithmetic import basis_point_amount, exact_difference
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
        if self.net.amount <= 0 or self.discount.amount != exact_difference(
            self.base.amount, self.net.amount
        ):
            raise InvalidPricingError("Inconsistent discount identity")
        if not isinstance(self.nominal_pct, Decimal):
            raise InvalidPricingError("Typed nominal percentage required")


class DiscountCalculator:
    @staticmethod
    def _net(base: Money, basis_points: int) -> Money:
        return Money(basis_point_amount(base.amount, 10000 - basis_points), base.currency)

    def exact_grid(self, resolution: PolicyResolution) -> Iterator[tuple[Decimal, Money]]:
        """Bounded exact quotes from one isolated, validated commercial snapshot.

        No payable conversion or authorization occurs here. The winner must still
        pass requested(), PaymentCalculator and PricingValidator before persistence.
        """
        snapshot = checked_resolution(resolution)
        if snapshot.status is not PolicyResolutionStatus.SELECTED:
            raise InvalidPricingError("Selected resolution required")
        assert snapshot.selected is not None and snapshot.context is not None
        limits = snapshot.selected.policy_version.terms.discount_limits
        base = Money(snapshot.context.outstanding_amount, snapshot.context.currency)
        minimum = Money(limits.minimum_pct, base.currency).cents
        maximum = Money(limits.maximum_pct, base.currency).cents
        for points in range(minimum, maximum + 1):
            yield Money.from_cents(points).amount, self._net(base, points)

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
        net = self._net(base, basis_points)
        return DiscountCalculation(
            FinancialProvenance(snapshot),
            base,
            Money(exact_difference(base.amount, net.amount), base.currency),
            net,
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
