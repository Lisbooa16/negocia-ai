from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from modules.agreements.domain.consent import AcceptedPayment, AcceptOfferCommand, AgreementTerms
from modules.agreements.domain.lifecycle import (
    TRANSITIONS,
    Agreement,
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.negotiation.domain.session import NegotiationError


def terms():
    return AgreementTerms(
        uuid4(),
        uuid4(),
        uuid4(),
        "Credor sintético",
        uuid4(),
        "debt-1",
        uuid4(),
        3,
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        1,
        Decimal("100"),
        Decimal("86.30"),
        Decimal("98.54"),
        Decimal("85.04002"),
        Decimal("1.25998"),
        Decimal("1.26"),
        Decimal("0.00002"),
        "CASH",
        Decimal("0"),
        (AcceptedPayment(1, "CASH", None, Decimal("1.26"), date(2027, 1, 31)),),
        datetime(2027, 1, 1, tzinfo=UTC),
    )


def command():
    t = terms()
    return AcceptOfferCommand(
        t.session_id, t.session_version, t.revision_id, t.option_id, 1, t.digest(), True, uuid4()
    )


def test_canonical_roundtrip_and_field_order():
    t = terms()
    reordered = dict(reversed(list(t.payload().items())))
    restored = AgreementTerms.restore(reordered)
    assert restored == t
    assert restored.canonical() == t.canonical()
    assert restored.digest() == t.digest()
    assert t.payload()["exact_total"] == "1.25998"
    assert t.payload()["conversion_adjustment"] == "0.00002"
    assert replace(t, creditor_name="Outro").digest() != t.digest()


@pytest.mark.parametrize(
    "field,value",
    [
        ("accepted", False),
        ("accepted", None),
        ("accepted", 1),
        ("accepted", "true"),
        ("expected_session_version", True),
        ("expected_session_version", 0),
        ("terms_schema_version", True),
        ("terms_schema_version", 2),
        ("terms_hash", "A" * 64),
        ("terms_hash", "a" * 63),
        ("terms_hash", None),
        ("session_id", "invalid"),
        ("offer_revision_id", None),
        ("offer_option_id", 1),
        ("idempotency_key", "invalid"),
    ],
)
def test_strict_acceptance(field, value):
    with pytest.raises(NegotiationError, match="invalid_request"):
        replace(command(), **{field: value})


def test_intent_ignores_key_and_includes_exact_intention():
    c = command()
    assert c.intent() == replace(c, idempotency_key=uuid4()).intent()
    assert c.intent() != replace(c, terms_hash="b" * 64).intent()
    assert c.intent() != replace(c, expected_session_version=4).intent()


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("tenant_id", "invalid"),
        ("session_version", True),
        ("balance_version", 0),
        ("creditor_name", ""),
        ("mode", "PIX"),
        ("conversion_adjustment", Decimal("0")),
        ("payable_total", Decimal("1.27")),
        ("discount_amount", Decimal("0")),
        ("payments", ()),
        ("down_payment", Decimal("1")),
    ],
)
def test_terms_reject_corruption(field, value):
    with pytest.raises(NegotiationError):
        replace(terms(), **{field: value})


@pytest.mark.parametrize(
    "mutation",
    [
        lambda x: {**x, "extra": 1},
        lambda x: {**x, "exact_total": 1.25998},
        lambda x: {**x, "payments": [{"amount": "1.26"}]},
        lambda x: {**x, "payments": "invalid"},
        lambda x: {**x, "schema_version": 2},
    ],
)
def test_restore_closed_schema(mutation):
    with pytest.raises(NegotiationError):
        AgreementTerms.restore(mutation(terms().payload()))


@pytest.mark.parametrize("source", list(AgreementStatus))
@pytest.mark.parametrize("target", list(AgreementStatus))
def test_transition_matrix_requires_scoped_trusted_facts(source, target):
    now = datetime(2027, 1, 1, tzinfo=UTC)
    a = Agreement(uuid4(), uuid4(), uuid4(), uuid4(), source, 1, now, now)
    reason = {
        AgreementStatus.ACTIVE: TransitionReason.REGULARIZATION_CONFIRMED
        if source is AgreementStatus.OVERDUE
        else TransitionReason.PAYMENT_CONFIRMED,
        AgreementStatus.OVERDUE: TransitionReason.OBLIGATION_OVERDUE,
        AgreementStatus.SETTLED: TransitionReason.FULL_SETTLEMENT_CONFIRMED,
        AgreementStatus.BREACHED: TransitionReason.BREACH_APPROVED,
        AgreementStatus.CANCELLED: TransitionReason.CANCELLATION_APPROVED,
    }.get(target, TransitionReason.PAYMENT_CONFIRMED)
    evidence = TransitionEvidence(a.tenant_id, a.id, 1, target, reason, uuid4(), now, True, uuid4())
    if target in TRANSITIONS[source]:
        updated = a.transition(target, 1, now, evidence)
        assert updated.status is target
        assert updated.version == 2
        assert a.version == 1
        with pytest.raises(NegotiationError):
            a.transition(target, 1, now, replace(evidence, facts_confirmed=False))
    else:
        with pytest.raises(NegotiationError, match="invalid_transition"):
            a.transition(target, 1, now, evidence)


@pytest.mark.parametrize("change", ["missing", "scope", "version", "future", "reason", "reference"])
def test_evidence_rejections(change):
    now = datetime(2027, 1, 1, tzinfo=UTC)
    a = Agreement(uuid4(), uuid4(), uuid4(), uuid4(), AgreementStatus.PENDING_PAYMENT, 1, now, now)
    e = TransitionEvidence(
        a.tenant_id,
        a.id,
        1,
        AgreementStatus.ACTIVE,
        TransitionReason.PAYMENT_CONFIRMED,
        uuid4(),
        now,
        True,
    )
    e = {
        "missing": None,
        "scope": replace(e, tenant_id=uuid4()),
        "version": replace(e, agreement_version=2),
        "future": replace(e, observed_at=now + timedelta(seconds=1)),
        "reason": replace(e, reason=TransitionReason.FULL_SETTLEMENT_CONFIRMED),
        "reference": replace(e, reference=None),
    }[change]
    with pytest.raises(NegotiationError):
        a.transition(AgreementStatus.ACTIVE, 1, now, e)


def test_stale_version_and_regressive_clock():
    now = datetime(2027, 1, 1, tzinfo=UTC)
    a = Agreement(uuid4(), uuid4(), uuid4(), uuid4(), AgreementStatus.PENDING_PAYMENT, 1, now, now)
    with pytest.raises(NegotiationError, match="version_conflict"):
        a.transition(AgreementStatus.ACTIVE, True, now, None)
    with pytest.raises(NegotiationError, match="invalid_clock"):
        a.transition(AgreementStatus.ACTIVE, 1, now - timedelta(seconds=1), None)
