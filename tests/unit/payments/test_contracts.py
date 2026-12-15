from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from modules.payments.domain.contracts import (
    Capabilities,
    ChargeQuery,
    ChargeResult,
    ChargeStatus,
    CreateChargeCommand,
    FinancialConfiguration,
    GatewayError,
    GatewayFailure,
    PaymentError,
    TolerancePolicy,
    transition,
)
from modules.payments.infrastructure.gateways import UnavailablePaymentGateway
from modules.shared.domain.currency import Currency
from modules.shared.domain.money import Money


def command():
    config = FinancialConfiguration(
        uuid4(),
        uuid4(),
        uuid4(),
        1,
        "synthetic",
        "account",
        Capabilities(*([True] * 8)),
        True,
        "env:PAYMENT_KEY",
        "env:WEBHOOK_KEY",
        600,
    )
    return CreateChargeCommand(
        uuid4(),
        str(uuid4()),
        str(uuid4()),
        config,
        Money(Decimal("1.26"), Currency.BRL),
        datetime.now(UTC) + timedelta(minutes=10),
    )


def result(cmd):
    return ChargeResult(
        f"external:{cmd.charge_id}",
        cmd.external_reference,
        cmd.configuration.account,
        ChargeStatus.PENDING,
        cmd.amount,
        cmd.expires_at,
        datetime.now(UTC),
        "synthetic-test-only",
    )


def test_exact_cents_and_response():
    cmd = command()
    assert cmd.amount.cents == 126
    result(cmd).validate(cmd)
    assert "account='account'" not in repr(cmd.configuration)
    assert "PAYMENT_KEY" not in repr(cmd.configuration)
    with pytest.raises(ValueError):
        replace(cmd, amount=Money(Decimal("1.25998"), Currency.BRL))


@pytest.mark.parametrize(
    "changes",
    [
        {"account": "wrong"},
        {"external_reference": "wrong"},
        {"amount": Money.from_cents(125)},
        {"status": "alien"},
        {"pix_copy_paste": ""},
        {"pix_copy_paste": "x" * 4097},
        {"qr_code": "https://untrusted/image"},
    ],
)
def test_invalid_provider_response(changes):
    cmd = command()
    with pytest.raises(PaymentError):
        replace(result(cmd), **changes).validate(cmd)


@pytest.mark.parametrize("before", list(ChargeStatus))
def test_late_confirmation_is_preserved(before):
    assert transition(before, ChargeStatus.CONFIRMED) is ChargeStatus.CONFIRMED


@pytest.mark.parametrize("after", [s for s in ChargeStatus if s is not ChargeStatus.CONFIRMED])
def test_confirmation_never_regresses(after):
    with pytest.raises(PaymentError, match="invalid_charge_transition"):
        transition(ChargeStatus.CONFIRMED, after)


@pytest.mark.parametrize("field", list(Capabilities.__dataclass_fields__))
def test_insufficient_capabilities(field):
    config = command().configuration
    config = replace(config, capabilities=replace(config.capabilities, **{field: False}))
    with pytest.raises(GatewayError):
        config.validate(config.tenant_id, config.creditor_id)


def test_config_cross_tenant_and_default_composition():
    cmd = command()
    with pytest.raises(GatewayError):
        cmd.configuration.validate(uuid4(), cmd.configuration.creditor_id)
    with pytest.raises(GatewayError) as error:
        UnavailablePaymentGateway().create_charge(cmd)
    assert error.value.kind is GatewayFailure.UNAVAILABLE
    with pytest.raises(GatewayError):
        UnavailablePaymentGateway().get_charge(
            ChargeQuery(cmd.external_reference, cmd.idempotency_key, cmd.configuration)
        )


@pytest.mark.parametrize("inclusive,expected", [(True, True), (False, False)])
def test_tolerance_boundary_and_leap_year(inclusive, expected):
    policy = TolerancePolicy(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "approval",
        date(2024, 1, 1),
        date(2024, 12, 31),
        1,
        inclusive,
    )
    assert policy.overdue(date(2024, 2, 28), date(2024, 2, 29)) is expected
    assert policy.overdue(date(2024, 2, 28), date(2024, 3, 1))


def aggregate():
    from modules.payments.domain.contracts import PaymentCharge

    cmd = command()
    now = datetime.now(UTC)
    return PaymentCharge(
        cmd.charge_id,
        cmd.configuration.tenant_id,
        uuid4(),
        cmd.configuration.creditor_id,
        uuid4(),
        uuid4(),
        uuid4(),
        cmd.configuration.id,
        cmd.amount,
        ChargeStatus.CREATING,
        1,
        now,
        now,
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "untyped"},
        {"version": 0},
        {"version": True},
        {"amount": Money.from_cents(0)},
        {"status": "PENDING"},
        {"updated_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"created_at": datetime(2026, 1, 1)},
    ],
)
def test_charge_entity_rejects_invalid_identity_money_and_clock(changes):
    with pytest.raises(PaymentError):
        replace(aggregate(), **changes)


@pytest.mark.parametrize("expected", [True, 0, 2])
def test_charge_entity_versions_are_strict(expected):
    with pytest.raises(PaymentError, match="charge_version_conflict"):
        aggregate().advance(ChargeStatus.PENDING, expected, datetime.now(UTC))


def test_charge_entity_clock_cannot_regress():
    entity = aggregate()
    with pytest.raises(PaymentError, match="invalid_charge_clock"):
        entity.advance(ChargeStatus.PENDING, 1, entity.updated_at - timedelta(seconds=1))
    with pytest.raises(PaymentError, match="invalid_charge_state"):
        transition("CONFIRMED", ChargeStatus.PENDING)


@pytest.mark.parametrize(
    "changes",
    [
        {"configuration_id": "untyped"},
        {"kind": "UNKNOWN"},
        {"amount_cents": True},
        {"amount_cents": -1},
        {"currency": "brl"},
        {"external_transaction_id": ""},
        {"occurred_at": datetime(2026, 1, 1)},
    ],
)
def test_financial_evidence_requires_normalized_types(changes):
    from modules.payments.domain.contracts import EventKind, VerifiedEvent

    event = VerifiedEvent(
        uuid4(),
        "event",
        "transaction",
        "charge",
        "reference",
        "account",
        EventKind.CONFIRMED,
        126,
        "BRL",
        datetime.now(UTC),
        "evidence",
    )
    with pytest.raises(PaymentError):
        replace(event, **changes)


@pytest.mark.parametrize(
    "change",
    [
        {"version": 0},
        {"version": True},
        {"operational": False},
        {"expiration_seconds": 0},
        {"expiration_seconds": 86401},
        {"provider": "https://untrusted"},
        {"credential_reference": "raw-secret"},
        {"capabilities": None},
    ],
)
def test_invalid_configuration_rejected(change):
    config = replace(command().configuration, **change)
    with pytest.raises(PaymentError):
        config.validate(config.tenant_id, config.creditor_id)


@pytest.mark.parametrize(
    "change",
    [
        {"charge_id": "untyped"},
        {"amount": Money.from_cents(0)},
        {"external_reference": "invalid ref"},
        {"expires_at": datetime(2026, 1, 1)},
    ],
)
def test_invalid_command(change):
    with pytest.raises(PaymentError):
        replace(command(), **change)


@pytest.mark.parametrize(
    "change",
    [
        {"effective_until": date(2023, 12, 31)},
        {"grace_days": -1},
        {"grace_days": True},
        {"inclusive": 1},
        {"approved_by": "untrusted approval"},
    ],
)
def test_invalid_tolerance(change):
    rule = TolerancePolicy(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "approval",
        date(2024, 1, 1),
        date(2024, 12, 31),
        0,
        False,
    )
    with pytest.raises(PaymentError):
        replace(rule, **change).overdue(date(2024, 2, 28), date(2024, 3, 1))


@pytest.mark.parametrize("before,after", [(a, b) for a in ChargeStatus for b in ChargeStatus])
def test_charge_transition_matrix(before, after):
    allowed = {
        "CREATING": set(ChargeStatus),
        "UNKNOWN": set(ChargeStatus) - {ChargeStatus.CREATING},
        "PENDING": {
            ChargeStatus.PENDING,
            ChargeStatus.UNKNOWN,
            ChargeStatus.CONFIRMED,
            ChargeStatus.EXPIRED,
            ChargeStatus.CANCELLED,
        },
        "CONFIRMED": {ChargeStatus.CONFIRMED},
        "EXPIRED": {ChargeStatus.EXPIRED, ChargeStatus.CONFIRMED},
        "FAILED": {ChargeStatus.FAILED, ChargeStatus.CONFIRMED},
        "CANCELLED": {ChargeStatus.CANCELLED, ChargeStatus.CONFIRMED},
    }
    if after in allowed[before]:
        assert transition(before, after) is after
    else:
        with pytest.raises(PaymentError):
            transition(before, after)
