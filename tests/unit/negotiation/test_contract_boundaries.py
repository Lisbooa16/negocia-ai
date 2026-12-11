"""Contract and tampering regressions at every pricing trust boundary."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from modules.negotiation.domain.contracts import (
    FinancialProvenance,
    InvalidPricingError,
    PricingRejection,
)
from modules.negotiation.domain.discount_calculator import checked_discount
from modules.negotiation.domain.payment_calculator import checked_plan
from modules.negotiation.domain.pricing_validator import FinancialAcceptance, PricingValidator
from modules.policy.domain.policy_resolution import (
    PolicyResolution,
    PolicyResolutionReason,
    PolicyResolutionStatus,
)
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import Money
from tests.unit.negotiation.test_validator import flow


@pytest.mark.parametrize(
    "target,changes",
    [
        ("discount", {"provenance": None}),
        ("discount", {"base": None}),
        ("discount", {"net": Money.from_cents(1)}),
        ("discount", {"nominal_pct": "52"}),
        ("plan", {"discount": None}),
        ("plan", {"down_payment": None}),
        ("plan", {"installments": []}),
        ("plan", {"installments": ()}),
        ("plan", {"installments": (None,) * 12}),
        ("plan", {"down_payment": Money.from_cents(1)}),
        ("schedule", {"plan": None}),
        ("schedule", {"convention": "NO_ADJUSTMENT"}),
        ("schedule", {"items": []}),
        ("schedule", {"items": (None,)}),
        ("schedule", {"first_payment_date": datetime(2026, 12, 11)}),
    ],
)
def test_result_construction_rejects_inconsistent_contracts(target, changes):
    _, discount, plan, schedule = flow()
    with pytest.raises(ValueError):
        replace({"discount": discount, "plan": plan, "schedule": schedule}[target], **changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "INSTALLMENT"},
        {"amount": None},
        {"amount": Money.from_cents(0)},
        {"installment_index": True},
        {"installment_index": 25},
        {"due_date": datetime(2026, 12, 11)},
    ],
)
def test_scheduled_item_requires_strict_contract(changes):
    item = flow()[3].items[0]
    with pytest.raises(InvalidPricingError):
        replace(item, **changes)


def test_schedule_identity_order_and_first_date():
    _, _, _, schedule = flow()
    item = schedule.items[0]
    with pytest.raises(InvalidPricingError):
        replace(schedule, items=(item, item))
    with pytest.raises(InvalidPricingError):
        replace(schedule, first_payment_date=schedule.first_payment_date + timedelta(days=1))
    with pytest.raises(InvalidPricingError):
        replace(schedule, items=(replace(item, amount=Money.from_cents(1)),))
    with pytest.raises(InvalidPricingError):
        replace(item, kind=type(item.kind).CASH)


@pytest.mark.parametrize(
    "part,field,value",
    [
        (1, "provenance", None),
        (1, "base", None),
        (2, "down_payment", None),
        (3, "items", []),
        (3, "items", (None,)),
        (3, "convention", "NO_ADJUSTMENT"),
    ],
)
def test_validator_raises_for_structural_corruption(part, field, value):
    values = list(deepcopy(flow()))
    object.__setattr__(values[part], field, value)
    with pytest.raises(InvalidPricingError):
        PricingValidator().validate(*values)


def test_preserved_commercial_reasons_and_no_partial_conditions():
    values = list(deepcopy(flow()))
    object.__setattr__(values[1], "nominal_pct", Decimal("100"))
    assert PricingValidator().validate(*values).reason.value == "INVALID_PERCENTAGE"
    values = list(deepcopy(flow()))
    object.__setattr__(
        values[3], "first_payment_date", values[3].first_payment_date - timedelta(days=1)
    )
    assert PricingValidator().validate(*values).reason.value == "INVALID_FIRST_PAYMENT_DAYS"
    values = list(deepcopy(flow()))
    object.__setattr__(
        values[3], "first_payment_date", values[3].first_payment_date + timedelta(days=16)
    )
    result = PricingValidator().validate(*values)
    assert result.reason.value == "FIRST_PAYMENT_DEADLINE_EXCEEDED"
    assert repr(result).count("amount") == 0
    assert not hasattr(result, "schedule")


def test_rejection_provenance_and_acceptance_contracts():
    source, discount, plan, schedule = flow()
    with pytest.raises(InvalidPricingError):
        PricingRejection("INVALID_PERCENTAGE")
    negative = PolicyResolution(
        PolicyResolutionStatus.NO_APPLICABLE_POLICY,
        source.context,
        reason=PolicyResolutionReason.NO_APPLICABLE_POLICY,
    )
    with pytest.raises(InvalidPricingError):
        FinancialProvenance(negative)
    with pytest.raises(InvalidPricingError):
        FinancialAcceptance(None, plan, schedule)
    with pytest.raises(InvalidPricingError):
        FinancialAcceptance(flow()[1], plan, schedule)
    with pytest.raises(InvalidPricingError):
        checked_plan(None)
    corrupted = deepcopy(plan)
    values = list(corrupted.installments)
    values[0], values[1] = Money.from_cents(20001), Money.from_cents(19999)
    object.__setattr__(corrupted, "installments", tuple(values))
    with pytest.raises(InvalidPricingError):
        checked_plan(corrupted)
    corrupted = deepcopy(discount)
    object.__setattr__(corrupted, "provenance", None)
    with pytest.raises(InvalidPricingError):
        checked_discount(corrupted)
    with pytest.raises(ValueError):
        Money(Decimal("1.005"), "BRL").to_payable()
    assert Money(Decimal("1.005"), Currency.BRL).to_payable().payable.cents == 101


def test_discount_revalidation_detects_sum_preserving_tamper():
    discount = deepcopy(flow()[1])
    object.__setattr__(discount, "net", Money.from_cents(240001))
    object.__setattr__(discount, "discount", Money.from_cents(259999))
    with pytest.raises(InvalidPricingError, match="Inconsistent calculated discount"):
        checked_discount(discount)


def test_pricing_does_not_load_timezone_data_during_calculation(monkeypatch):
    from modules.negotiation.domain import contracts

    def reject_loading(*args, **kwargs):
        raise AssertionError("Pricing must not load external timezone data")

    monkeypatch.setattr(contracts, "ZoneInfo", reject_loading)
    assert isinstance(PricingValidator().validate(*flow()), FinancialAcceptance)
