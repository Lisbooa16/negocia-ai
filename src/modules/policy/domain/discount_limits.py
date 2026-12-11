"""Percentage eligibility only; acceptance does not authorize an offer."""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from modules.shared.domain.decimals import exact_amount

from .exceptions import InvalidPolicyError


def percentage(value: Decimal) -> Decimal:
    """Validate exact percentage units, without rounding or global context changes."""
    try:
        result = exact_amount(value)
    except ValueError:
        raise InvalidPolicyError("Invalid decimal amount") from None
    if result > Decimal("99.99"):
        raise InvalidPolicyError("Percentage exceeds 99.99")
    return result


class DiscountRejectionReason(StrEnum):
    INVALID_PERCENTAGE = "INVALID_PERCENTAGE"
    BELOW_MINIMUM = "BELOW_MINIMUM"
    ABOVE_MAXIMUM = "ABOVE_MAXIMUM"


@dataclass(frozen=True, slots=True)
class DiscountDecision:
    """A percentage decision, never financial eligibility or negotiation authorization."""

    accepted: bool
    percentage: Decimal | None = field(repr=False)
    reason: DiscountRejectionReason | None

    def __post_init__(self) -> None:
        if type(self.accepted) is not bool:
            raise InvalidPolicyError("Boolean decision required")
        if self.accepted:
            if self.reason is not None or self.percentage is None:
                raise InvalidPolicyError("Invalid accepted decision")
            object.__setattr__(self, "percentage", percentage(self.percentage))
        elif self.percentage is not None or not isinstance(self.reason, DiscountRejectionReason):
            raise InvalidPolicyError("Invalid rejected decision")


@dataclass(frozen=True, slots=True)
class DiscountLimits:
    """Inclusive commercial limits from one policy snapshot, in percentage units."""

    minimum_pct: Decimal = field(repr=False)
    initial_pct: Decimal = field(repr=False)
    maximum_pct: Decimal = field(repr=False)

    def __post_init__(self) -> None:
        for name in ("minimum_pct", "initial_pct", "maximum_pct"):
            object.__setattr__(self, name, percentage(getattr(self, name)))
        if not self.minimum_pct <= self.initial_pct <= self.maximum_pct:
            raise InvalidPolicyError("Invalid discount order")

    def evaluate(self, requested: object) -> DiscountDecision:
        if not isinstance(requested, Decimal):
            return DiscountDecision(False, None, DiscountRejectionReason.INVALID_PERCENTAGE)
        try:
            value = percentage(requested)
        except InvalidPolicyError:
            return DiscountDecision(False, None, DiscountRejectionReason.INVALID_PERCENTAGE)
        if value < self.minimum_pct:
            return DiscountDecision(False, None, DiscountRejectionReason.BELOW_MINIMUM)
        if value > self.maximum_pct:
            return DiscountDecision(False, None, DiscountRejectionReason.ABOVE_MAXIMUM)
        return DiscountDecision(True, value, None)
