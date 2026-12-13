"""Versioned, closed schema for immutable financial snapshots; never pickle/import input."""

from collections.abc import Callable
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import cast
from uuid import UUID

from modules.negotiation.domain.contracts import FinancialProvenance
from modules.negotiation.domain.discount_calculator import DiscountCalculation
from modules.negotiation.domain.payment_calculator import PaymentPlan
from modules.negotiation.domain.payment_schedule import (
    BusinessDayConvention,
    PaymentKind,
    PaymentSchedule,
    ScheduledPayment,
)
from modules.negotiation.domain.pricing_validator import FinancialAcceptance, PricingValidator
from modules.negotiation.domain.session import NegotiationError
from modules.policy.domain.payment_terms import PaymentMode
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_candidate import PolicyCandidate, PolicyScope
from modules.policy.domain.policy_resolution import PolicyResolution, PolicyResolutionStatus
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from modules.policy.domain.selection_context import PolicySelectionContext
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import MonetaryConversion, Money

TYPES = {
    cls.__name__: cls
    for cls in (
        FinancialProvenance,
        DiscountCalculation,
        PaymentPlan,
        PaymentSchedule,
        ScheduledPayment,
        FinancialAcceptance,
        NegotiationPolicy,
        PolicyCandidate,
        PolicyResolution,
        PolicyTerms,
        NegotiationPolicyVersion,
        PolicySelectionContext,
        SelectionCriteria,
        MonetaryConversion,
        Money,
        BusinessDayConvention,
        PaymentKind,
        PaymentMode,
        PolicyScope,
        PolicyResolutionStatus,
        PolicyVersionStatus,
        Currency,
    )
}


def encode(value):
    if isinstance(value, StrEnum):
        return {"type": type(value).__name__, "value": value.value}
    if value is None or type(value) in (str, int, bool):
        return value
    if isinstance(value, (Decimal, UUID, datetime, date)):
        return {"type": type(value).__name__, "value": str(value)}
    if isinstance(value, tuple):
        return {"type": "tuple", "value": [encode(item) for item in value]}
    if is_dataclass(value) and type(value).__name__ in TYPES:
        return {
            "type": type(value).__name__,
            "fields": {f.name: encode(getattr(value, f.name)) for f in fields(value)},
        }
    raise NegotiationError("offer_state_unavailable", 503)


def decode(value, depth=0):
    if depth > 24:
        raise ValueError("snapshot depth")
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is not dict or type(value.get("type")) is not str:
        raise ValueError("snapshot shape")
    tag = value["type"]
    if tag == "tuple":
        if (
            set(value) != {"type", "value"}
            or type(value["value"]) is not list
            or len(value["value"]) > 25
        ):
            raise ValueError("snapshot tuple")
        return tuple(decode(item, depth + 1) for item in value["value"])
    primitives = {
        "Decimal": Decimal,
        "UUID": UUID,
        "datetime": datetime.fromisoformat,
        "date": date.fromisoformat,
    }
    cls = TYPES.get(tag)
    if tag in primitives or (cls is not None and issubclass(cls, StrEnum)):
        if (
            set(value) != {"type", "value"}
            or type(value["value"]) is not str
            or len(value["value"]) > 100
        ):
            raise ValueError("snapshot scalar")
        if tag == "Decimal":
            number = Decimal(value["value"])
            exponent = number.as_tuple().exponent
            if not number.is_finite() or type(exponent) is not int or not -6 <= exponent <= 2:
                raise ValueError("snapshot decimal")
        factory = cast(Callable[[str], object], primitives.get(tag, cls))
        return factory(value["value"])

    if (
        cls is None
        or not is_dataclass(cls)
        or set(value) != {"type", "fields"}
        or set(value["fields"]) != {f.name for f in fields(cls)}
    ):
        raise ValueError("snapshot fields")
    return cls(**{key: decode(item, depth + 1) for key, item in value["fields"].items()})


def dump(acceptance: FinancialAcceptance):
    return {"schema": 1, "financial": encode(acceptance)}


def load(snapshot) -> FinancialAcceptance:
    try:
        if (
            type(snapshot) is not dict
            or set(snapshot) != {"schema", "financial"}
            or type(snapshot["schema"]) is not int
            or snapshot["schema"] != 1
        ):
            raise ValueError("snapshot schema")
        result = decode(snapshot["financial"])
        if type(result) is not FinancialAcceptance:
            raise ValueError("snapshot root")
        checked = PricingValidator().validate(
            result.discount.provenance.resolution, result.discount, result.plan, result.schedule
        )
        if type(checked) is not FinancialAcceptance or result != checked:
            raise ValueError("snapshot financial consistency")
        return result
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise NegotiationError("offer_state_unavailable", 503) from None
