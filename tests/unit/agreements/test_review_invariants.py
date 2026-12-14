from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from modules.agreements.domain.consent import AcceptedPayment, AgreementTerms
from modules.agreements.domain.lifecycle import (
    Agreement,
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.negotiation.domain.session import NegotiationError

from .test_contracts import terms


@pytest.mark.parametrize(
    "change",
    [
        {"sequence": True},
        {"sequence": 0},
        {"sequence": 26},
        {"kind": "PIX"},
        {"due_date": datetime(2027, 1, 1, tzinfo=UTC)},
        {"amount": Decimal("0")},
        {"kind": "INSTALLMENT", "index": True},
        {"kind": "INSTALLMENT", "index": 0},
        {"kind": "INSTALLMENT", "index": 25},
        {"index": 1},
    ],
)
def test_contractual_obligations_reject_invalid_identity_amount_and_calendar(change):
    payment = terms().payments[0]
    with pytest.raises(NegotiationError, match="invalid_terms"):
        replace(payment, **change)


def residuals():
    return (
        AcceptedPayment(1, "INSTALLMENT", 1, Decimal("0.63"), date(2027, 1, 31)),
        AcceptedPayment(2, "INSTALLMENT", 2, Decimal("0.63"), date(2027, 2, 28)),
    )


@pytest.mark.parametrize(
    "corruption",
    ["type", "sequence", "sum", "dates", "residual_index", "entry", "entry_amount", "count"],
)
def test_schedule_contract_rejects_corruption_before_hashing(corruption):
    source = terms()
    payments = residuals()
    if corruption == "type":
        change = {"payments": (object(),)}
    elif corruption == "sequence":
        change = {"payments": (replace(source.payments[0], sequence=2),)}
    elif corruption == "sum":
        change = {"payable_total": Decimal("1.27"), "conversion_adjustment": Decimal("0.01002")}
    elif corruption == "dates":
        change = {
            "mode": "INSTALLMENTS",
            "payments": (payments[0], replace(payments[1], due_date=payments[0].due_date)),
        }
    elif corruption == "residual_index":
        change = {
            "mode": "INSTALLMENTS",
            "payments": (replace(payments[0], index=2), replace(payments[1], index=1)),
        }
    elif corruption == "entry":
        change = {"mode": "INSTALLMENTS", "payments": payments, "down_payment": Decimal("0.26")}
    elif corruption == "entry_amount":
        change = {
            "mode": "INSTALLMENTS",
            "down_payment": Decimal("0.25"),
            "payments": (
                AcceptedPayment(1, "DOWN_PAYMENT", None, Decimal("0.26"), date(2027, 1, 31)),
                AcceptedPayment(2, "INSTALLMENT", 1, Decimal("0.50"), date(2027, 2, 28)),
                AcceptedPayment(3, "INSTALLMENT", 2, Decimal("0.50"), date(2027, 3, 31)),
            ),
        }
    else:
        change = {
            "mode": "INSTALLMENTS",
            "payments": (replace(payments[0], amount=Decimal("1.26")),),
        }
    with pytest.raises(NegotiationError, match="invalid_terms"):
        replace(source, **change)


def test_restore_rejects_nonstring_payment_amount():
    payload = terms().payload()
    payload["payments"][0]["amount"] = 1.26
    with pytest.raises(NegotiationError, match="agreement_state_unavailable"):
        AgreementTerms.restore(payload)


@pytest.mark.parametrize(
    "change", [{"id": "foreign"}, {"version": True}, {"status": "ACTIVE"}, {"version": 0}]
)
def test_operational_aggregate_requires_typed_identity_and_version(change):
    now = datetime(2027, 1, 1, tzinfo=UTC)
    source = Agreement(
        uuid4(), uuid4(), uuid4(), uuid4(), AgreementStatus.PENDING_PAYMENT, 1, now, now
    )
    with pytest.raises(NegotiationError, match="invalid_agreement"):
        replace(source, **change)


@pytest.mark.parametrize(
    "target,source,reason",
    [
        (AgreementStatus.CANCELLED, AgreementStatus.ACTIVE, TransitionReason.CANCELLATION_APPROVED),
        (AgreementStatus.BREACHED, AgreementStatus.OVERDUE, TransitionReason.BREACH_APPROVED),
    ],
)
@pytest.mark.parametrize("rule", [None, True, "unverified-rule"])
def test_break_and_cancel_require_a_verified_rule_version(target, source, reason, rule):
    now = datetime(2027, 1, 1, tzinfo=UTC)
    agreement = Agreement(uuid4(), uuid4(), uuid4(), uuid4(), source, 1, now, now)
    evidence = TransitionEvidence(
        agreement.tenant_id, agreement.id, 1, target, reason, uuid4(), now, True, rule
    )
    with pytest.raises(NegotiationError, match="invalid_evidence"):
        agreement.transition(target, 1, now, evidence)


def test_aggregate_clock_and_optional_rule_are_validated():
    now = datetime(2027, 1, 1, tzinfo=UTC)
    source = Agreement(
        uuid4(), uuid4(), uuid4(), uuid4(), AgreementStatus.PENDING_PAYMENT, 1, now, now
    )
    with pytest.raises(NegotiationError, match="invalid_agreement"):
        replace(source, updated_at=now - timedelta(microseconds=1))
    evidence = TransitionEvidence(
        source.tenant_id,
        source.id,
        1,
        AgreementStatus.ACTIVE,
        TransitionReason.PAYMENT_CONFIRMED,
        uuid4(),
        now,
        True,
        "not-a-UUID",
    )
    with pytest.raises(NegotiationError, match="invalid_evidence"):
        source.transition(AgreementStatus.ACTIVE, 1, now, evidence)
