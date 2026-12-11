from dataclasses import FrozenInstanceError, asdict, replace
from decimal import ROUND_UP, Decimal, Inexact, Rounded, localcontext

import pytest

from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.payment_limits import PaymentDecision
from modules.policy.domain.payment_limits import PaymentRejectionReason as R
from modules.policy.domain.payment_terms import PaymentMode as M
from modules.policy.domain.payment_terms import PaymentTerms
from modules.shared.domain.currency import Currency
from tests.unit.policy.helpers import terms
from tests.unit.policy.test_versioning import history

D = Decimal


def limits(**changes):
    return replace(terms().payment_limits, **changes)


def proposal(**changes):
    return replace(
        PaymentTerms(M.INSTALLMENTS, D("5000"), D("500"), (D("450"),) * 10, Currency.BRL), **changes
    )


INVALID_MONEY = [
    None,
    True,
    False,
    1,
    1.0,
    "1",
    *map(
        D,
        [
            "NaN",
            "sNaN",
            "Infinity",
            "-Infinity",
            "-1",
            "0.001",
            "1.000",
            "10000000000000000",
            "1E-999999",
        ],
    ),
]


@pytest.mark.parametrize("field", ["total_amount", "down_payment_amount", "installments"])
@pytest.mark.parametrize("value", INVALID_MONEY)
def test_invalid_money(field, value):
    with pytest.raises(InvalidPolicyError):
        proposal(**{field: (value, D("50")) if field == "installments" else value})


@pytest.mark.parametrize(
    "field,values",
    [
        ("max_installments", [0, -1, 25, True, 2.0, "2", None]),
        ("first_payment_max_days", [-1, 366, True, 1.0, "1", None]),
        ("offer_expiry_hours", [0, -1, 169, True, 1.0, "1", None]),
        ("min_installment_amount", [D("0"), *INVALID_MONEY]),
        ("min_down_payment_pct", [D("100"), *INVALID_MONEY]),
    ],
)
def test_invalid_configuration(field, values):
    for value in values:
        with pytest.raises(InvalidPolicyError):
            limits(**{field: value})
        with pytest.raises(InvalidPolicyError):
            terms(**{field: value})


@pytest.mark.parametrize("count", [1, 2, 24])
@pytest.mark.parametrize("pct", ["0", "99.99"])
def test_configuration_boundaries(count, pct):
    if count == 1 and pct != "0":
        with pytest.raises(InvalidPolicyError):
            limits(max_installments=count, min_down_payment_pct=D(pct))
    else:
        for days, hours in [(0, 1), (365, 168)]:
            assert limits(
                max_installments=count,
                min_down_payment_pct=D(pct),
                first_payment_max_days=days,
                offer_expiry_hours=hours,
            )
    assert limits(min_installment_amount=D("9999999999999999.99"))


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": "CASH"},
        {"currency": "BRL"},
        {"currency": None},
        {"installments": []},
        {"installments": [D("450")] * 10},
        {"installments": ()},
        {"installments": (object(),) * 25},
        {"installments": (D("5000"),)},
        {"mode": M.CASH, "installments": (D("2500"), D("2500"))},
        {"total_amount": D("0")},
        {"installments": (D("0"), D("4500"))},
    ],
)
def test_structure(changes):
    with pytest.raises(InvalidPolicyError):
        proposal(**changes)


@pytest.mark.parametrize(
    "changes,config,reason",
    [
        ({}, {}, None),
        (
            {
                "mode": M.CASH,
                "total_amount": D("1"),
                "down_payment_amount": D("0"),
                "installments": (D("1"),),
            },
            {},
            None,
        ),
        ({"mode": M.CASH, "installments": (D("4500"),)}, {}, R.INVALID_DOWN_PAYMENT),
        (
            {"mode": M.CASH, "down_payment_amount": D("0"), "installments": (D("4999.99"),)},
            {},
            R.TOTAL_MISMATCH,
        ),
        ({}, {"max_installments": 1, "min_down_payment_pct": D("0")}, R.INSTALLMENTS_NOT_ALLOWED),
        ({}, {"max_installments": 2}, R.INSTALLMENT_LIMIT_EXCEEDED),
        ({"down_payment_amount": D("5000")}, {}, R.INVALID_DOWN_PAYMENT),
        ({"down_payment_amount": D("5001")}, {}, R.INVALID_DOWN_PAYMENT),
        ({"down_payment_amount": D("499.99")}, {}, R.DOWN_PAYMENT_BELOW_MINIMUM),
        ({"down_payment_amount": D("0")}, {}, R.DOWN_PAYMENT_BELOW_MINIMUM),
        (
            {"down_payment_amount": D("0"), "installments": (D("2500"),) * 2},
            {"min_down_payment_pct": D("0")},
            None,
        ),
        (
            {"down_payment_amount": D("1"), "installments": (D("2499"), D("2500"))},
            {"min_down_payment_pct": D("0")},
            None,
        ),
        ({"down_payment_amount": D("1000"), "installments": (D("200"),) * 20}, {}, None),
        ({"installments": (D("100"), D("100"), D("49.99"))}, {}, R.INSTALLMENT_BELOW_MINIMUM),
        ({"installments": (D("50"), D("4450"))}, {}, None),
        ({"installments": (D("50.01"), D("4449.99"))}, {}, None),
        ({"installments": (D("450"),) * 9 + (D("449.99"),)}, {}, R.TOTAL_MISMATCH),
        ({"installments": (D("450"),) * 9 + (D("450.01"),)}, {}, R.TOTAL_MISMATCH),
        (
            {
                "total_amount": D("999.99"),
                "down_payment_amount": D("99.99"),
                "installments": (D("450"),) * 2,
            },
            {},
            R.DOWN_PAYMENT_BELOW_MINIMUM,
        ),
        (
            {
                "total_amount": D("999.99"),
                "down_payment_amount": D("100"),
                "installments": (D("450"), D("449.99")),
            },
            {},
            None,
        ),
        ({"total_amount": D("2900"), "installments": (D("100"),) * 24}, {}, None),
    ],
)
def test_commercial_decisions(changes, config, reason):
    assert limits(**config).evaluate(proposal(**changes)) == PaymentDecision(reason is None, reason)


@pytest.mark.parametrize("value", [None, True, 1.0, "1", D("1"), -1])
def test_invalid_deadlines(value):
    assert limits().evaluate_first_payment_days(value).reason is R.INVALID_FIRST_PAYMENT_DAYS
    assert limits().evaluate_offer_expiry_hours(value).reason is R.INVALID_OFFER_EXPIRY


def test_deadline_boundaries_and_independence():
    configured = limits()
    assert configured.evaluate(proposal()).accepted
    for days in (0, 15):
        assert configured.evaluate_first_payment_days(days).accepted
    assert configured.evaluate_first_payment_days(16).reason is R.FIRST_PAYMENT_DEADLINE_EXCEEDED
    for hours in (1, 48):
        assert configured.evaluate_offer_expiry_hours(hours).accepted
    assert configured.evaluate_offer_expiry_hours(0).reason is R.INVALID_OFFER_EXPIRY
    assert configured.evaluate_offer_expiry_hours(49).reason is R.OFFER_EXPIRY_LIMIT_EXCEEDED


@pytest.mark.parametrize(
    "accepted,reason",
    [(1, None), (True, R.TOTAL_MISMATCH), (False, None), (False, "TOTAL_MISMATCH")],
)
def test_invalid_decision(accepted, reason):
    with pytest.raises(InvalidPolicyError):
        PaymentDecision(accepted, reason)


def test_immutability():
    for obj, field, value in [
        (limits(), "max_installments", 2),
        (proposal(), "installments", ()),
        (PaymentDecision(True, None), "accepted", False),
    ]:
        assert not hasattr(obj, "__dict__")
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, value)
    assert limits() == limits()
    assert proposal() == proposal()


def test_exact_large_values_and_context():
    with localcontext() as ctx:
        ctx.prec = 1
        ctx.rounding = ROUND_UP
        ctx.traps[Inexact] = ctx.traps[Rounded] = True
        before = ctx.copy()
        configured = limits(min_down_payment_pct=D("0"))
        large = proposal(
            total_amount=D("9999999999999999.99"),
            down_payment_amount=D("0"),
            installments=(D("5000000000000000"), D("4999999999999999.99")),
        )
        assert configured.evaluate(large).accepted
        assert (
            configured.evaluate(replace(large, installments=(D("5000000000000000"),) * 2)).reason
            is R.TOTAL_MISMATCH
        )
        assert (
            configured.evaluate(
                replace(large, installments=(D("9999999999999999.99"),) * 24)
            ).reason
            is R.TOTAL_MISMATCH
        )
        assert limits().evaluate(proposal()).accepted
        assert ctx.prec == before.prec and ctx.rounding == before.rounding
        assert ctx.traps == before.traps and ctx.flags == before.flags


def test_boundary_revalidation():
    assert limits().evaluate(None).reason is R.INVALID_PAYMENT_TERMS
    corrupted = proposal()
    object.__setattr__(corrupted, "total_amount", D("NaN"))
    assert limits().evaluate(corrupted).reason is R.INVALID_PAYMENT_TERMS


def test_snapshots():
    _, old = history()
    snapshot = asdict(old.terms)
    new = replace(old, version=2, terms=terms(max_installments=2))
    assert old.terms.payment_limits.evaluate(proposal()).accepted
    assert new.terms.payment_limits.evaluate(proposal()).reason is R.INSTALLMENT_LIMIT_EXCEEDED
    assert asdict(old.terms) == snapshot
    assert "payment_limits" not in snapshot
    assert terms(**snapshot) == old.terms
    assert old.terms.discount_limits.evaluate(D("10")).accepted
