"""Shared pricing contracts. A snapshot is evidence, never an authorization."""

from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from zoneinfo import ZoneInfo

from modules.policy.domain.discount_limits import DiscountRejectionReason
from modules.policy.domain.payment_limits import PaymentRejectionReason
from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus

_BUSINESS_TIME_ZONE = ZoneInfo("America/Sao_Paulo")


class InvalidPricingError(ValueError):
    """Invalid contract or inconsistent financial state; not a business rejection."""


class PricingRejectionReason(StrEnum):
    RESOLUTION_NOT_SELECTED = "RESOLUTION_NOT_SELECTED"
    NON_POSITIVE_NET = "NON_POSITIVE_NET"
    NON_POSITIVE_PAYABLE = "NON_POSITIVE_PAYABLE"
    INVALID_PAYMENT_MODE = "INVALID_PAYMENT_MODE"
    INVALID_INSTALLMENT_COUNT = "INVALID_INSTALLMENT_COUNT"
    INSUFFICIENT_RESIDUAL = "INSUFFICIENT_RESIDUAL"
    INVALID_PAYMENT_DATE = "INVALID_PAYMENT_DATE"
    DATE_OVERFLOW = "DATE_OVERFLOW"
    PROVENANCE_MISMATCH = "PROVENANCE_MISMATCH"
    DISCOUNT_MISMATCH = "DISCOUNT_MISMATCH"
    PAYMENT_MISMATCH = "PAYMENT_MISMATCH"
    SCHEDULE_MISMATCH = "SCHEDULE_MISMATCH"


RejectionReason = PricingRejectionReason | DiscountRejectionReason | PaymentRejectionReason


def checked_resolution(resolution: PolicyResolution) -> PolicyResolution:
    if type(resolution) is not PolicyResolution:
        raise InvalidPricingError("Typed policy resolution required")
    # Existing policy validators canonicalize their own fields; validate an isolated
    # copy so an adversarial DTO cannot cause writes to the caller's snapshot.
    snapshot = deepcopy(resolution)
    snapshot.__post_init__()
    if snapshot.status is PolicyResolutionStatus.SELECTED:
        assert snapshot.context is not None
        if snapshot.context.as_of.astimezone(_BUSINESS_TIME_ZONE).date() != (
            snapshot.context.business_date
        ):
            raise InvalidPricingError("Inconsistent business date")
    return snapshot


@dataclass(frozen=True, slots=True)
class PricingRejection:
    reason: RejectionReason

    def __post_init__(self) -> None:
        if not isinstance(
            self.reason, (PricingRejectionReason, DiscountRejectionReason, PaymentRejectionReason)
        ):
            raise InvalidPricingError("Controlled rejection required")


@dataclass(frozen=True, slots=True)
class FinancialProvenance:
    resolution: PolicyResolution = field(repr=False)

    def __post_init__(self) -> None:
        snapshot = checked_resolution(self.resolution)
        if snapshot.status is not PolicyResolutionStatus.SELECTED:
            raise InvalidPricingError("Selected financial snapshot required")
        object.__setattr__(self, "resolution", snapshot)
