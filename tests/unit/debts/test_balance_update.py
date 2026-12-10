from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.debts.application.use_cases.list_balance_versions import ListBalanceVersions
from modules.debts.application.use_cases.update_debt_balance import UpdateDebtBalance
from modules.debts.domain.balance_update import MAX_VERSION, BalanceUpdateCommand
from modules.debts.domain.balance_version import BalanceReason, BalanceSource, DebtBalanceVersion
from modules.debts.domain.debt import Debt, DebtStatus
from modules.debts.domain.exceptions import BalanceConflictError, InvalidFinancialError
from modules.debts.domain.monetary_amount import Currency
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError


def command(**overrides):
    return BalanceUpdateCommand(
        **(
            dict(
                expected_version=1,
                external_update_reference="update-001",
                status=DebtStatus.OPEN,
                outstanding_amount=Decimal("4500"),
                source=BalanceSource.EXTERNAL,
                reason_code=BalanceReason.CREDITOR_BALANCE_UPDATE,
            )
            | overrides
        )
    )


def debt():
    return Debt.create(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "debt",
        Decimal("5000"),
        Decimal("5500"),
        Currency.BRL,
        date(2026, 8, 10),
    )


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.0, "1", None, MAX_VERSION + 1])
def test_strict_version(value):
    with pytest.raises(InvalidFinancialError):
        command(expected_version=value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        4500,
        4500.0,
        "4500",
        Decimal("0"),
        Decimal("-1"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("1.001"),
        Decimal("10000000000000000"),
    ],
)
def test_invalid_balance(value):
    with pytest.raises(InvalidFinancialError):
        command(outstanding_amount=value)


@pytest.mark.parametrize(
    "overrides",
    [
        dict(source=BalanceSource.INITIAL_REGISTRATION),
        dict(source="EXTERNAL"),
        dict(status="OPEN"),
        dict(reason_code="BALANCE_CORRECTION"),
        dict(reason_code=BalanceReason.INVALID_DEBT),
        dict(external_update_reference="space inside"),
        dict(external_update_reference="é"),
        dict(external_update_reference="a" * 101),
        dict(status=DebtStatus.SETTLED, reason_code=BalanceReason.SETTLEMENT_CONFIRMED),
        dict(status=DebtStatus.CANCELLED, reason_code=BalanceReason.INVALID_DEBT),
    ],
)
def test_invalid_command(overrides):
    with pytest.raises(InvalidFinancialError):
        command(**overrides)


@pytest.mark.parametrize(
    "status,amount,reason",
    [
        (DebtStatus.OPEN, Decimal("6000"), BalanceReason.BALANCE_CORRECTION),
        (DebtStatus.OPEN, Decimal("4000"), BalanceReason.CREDITOR_BALANCE_UPDATE),
        (DebtStatus.SETTLED, Decimal("0"), BalanceReason.SETTLEMENT_CONFIRMED),
        (DebtStatus.CANCELLED, None, BalanceReason.INVALID_DEBT),
        (DebtStatus.CANCELLED, None, BalanceReason.CREDITOR_CANCELLATION),
    ],
)
def test_transitions_and_immutable_snapshot(status, amount, reason):
    before = debt()
    update = command(status=status, outstanding_amount=amount, reason_code=reason)
    after, snapshot = update.apply(before, 42, datetime.now(UTC))
    assert before.balance_version == 1 and before.outstanding_amount == Decimal("5500")
    assert after.balance_version == snapshot.version == 2
    assert snapshot.previous_outstanding_amount == before.outstanding_amount
    assert snapshot.previous_status == DebtStatus.OPEN
    assert snapshot.outstanding_amount == after.outstanding_amount
    assert after.outstanding_amount == (before.outstanding_amount if amount is None else amount)
    for name in before.__dataclass_fields__:
        if name not in {"outstanding_amount", "status", "balance_version", "updated_at"}:
            assert getattr(before, name) == getattr(after, name)
    assert update.matches(snapshot)
    for value in (after, snapshot, update):
        with pytest.raises((FrozenInstanceError, TypeError)):
            value.status = DebtStatus.OPEN


@pytest.mark.parametrize("current", [DebtStatus.SETTLED, DebtStatus.CANCELLED])
@pytest.mark.parametrize("target", list(DebtStatus))
def test_terminal_states(current, target):
    original = replace(
        debt(),
        status=current,
        outstanding_amount=Decimal("0") if current == DebtStatus.SETTLED else Decimal("5500"),
    )
    params = {
        DebtStatus.OPEN: (Decimal("4000"), BalanceReason.BALANCE_CORRECTION),
        DebtStatus.SETTLED: (Decimal("0"), BalanceReason.SETTLEMENT_CONFIRMED),
        DebtStatus.CANCELLED: (None, BalanceReason.INVALID_DEBT),
    }
    amount, reason = params[target]
    with pytest.raises(BalanceConflictError, match="invalid_transition"):
        command(status=target, outstanding_amount=amount, reason_code=reason).apply(
            original, 42, datetime.now(UTC)
        )


def test_noop_stale_overflow_and_nonregressive_time():
    original = debt()
    with pytest.raises(BalanceConflictError, match="no_change"):
        command(outstanding_amount=original.outstanding_amount).apply(
            original, 42, original.updated_at
        )
    with pytest.raises(BalanceConflictError, match="version_conflict"):
        command(expected_version=2).apply(original, 42, original.updated_at)
    with pytest.raises(BalanceConflictError, match="version_conflict"):
        command(expected_version=MAX_VERSION).apply(
            replace(original, balance_version=MAX_VERSION), 42, original.updated_at
        )
    updated, _ = command().apply(original, 42, datetime(2000, 1, 1, tzinfo=UTC))
    assert updated.updated_at == original.updated_at


@pytest.mark.parametrize("amount", ["4500", "4500.0", "4500.00"])
def test_canonical_intent(amount):
    _, snapshot = command().apply(debt(), 42, datetime.now(UTC))
    assert command(outstanding_amount=Decimal(amount)).matches(snapshot)
    assert (
        command(external_update_reference=" UPDATE-001 ").external_update_reference == "update-001"
    )
    for change in [
        dict(expected_version=2),
        dict(outstanding_amount=Decimal("4501")),
        dict(source=BalanceSource.MANUAL),
        dict(reason_code=BalanceReason.BALANCE_CORRECTION),
    ]:
        assert not command(**change).matches(snapshot)


@pytest.mark.parametrize(
    "change",
    [
        dict(previous_status=None),
        dict(previous_outstanding_amount=None),
        dict(actor_id=None),
        dict(reason_code=None),
        dict(external_update_reference=None),
        dict(source=BalanceSource.INITIAL_REGISTRATION),
        dict(version=MAX_VERSION + 1),
    ],
)
def test_invalid_snapshot(change):
    _, snapshot = command().apply(debt(), 42, datetime.now(UTC))
    with pytest.raises(InvalidFinancialError):
        replace(snapshot, **change)


@pytest.mark.parametrize(
    "status,amount",
    [(DebtStatus.SETTLED, "0"), (DebtStatus.CANCELLED, "0"), (DebtStatus.CANCELLED, "5500")],
)
def test_direct_initial_snapshot_rejects_terminal_states(status, amount):
    initial = DebtBalanceVersion.initial(debt(), 42)
    # replace invokes the constructor, without the initial() factory guard.
    with pytest.raises(InvalidFinancialError, match="Invalid initial snapshot"):
        replace(initial, status=status, outstanding_amount=Decimal(amount))


def test_initial_snapshot_nulls():
    initial = DebtBalanceVersion.initial(debt(), 42)
    assert (
        initial.previous_status
        is initial.previous_outstanding_amount
        is initial.reason_code
        is None
    )
    with pytest.raises(InvalidFinancialError):
        replace(initial, previous_status=DebtStatus.OPEN)


@pytest.mark.parametrize(
    "offset,limit", [(-1, 20), (0, 0), (0, 101), (True, 20), (0, "20"), (0, 1.0)]
)
def test_pagination_validation(offset, limit):
    repository = Mock()
    with pytest.raises(InvalidFinancialError):
        ListBalanceVersions(repository).execute(TenantContext(uuid4(), 42), uuid4(), offset, limit)
    repository.list_versions.assert_not_called()


def test_context_command_and_delegation():
    repository = Mock()
    context, resource = TenantContext(uuid4(), 42), uuid4()
    update = command()
    assert (
        UpdateDebtBalance(repository).execute(context, resource, update)
        == repository.apply_update.return_value
    )
    repository.apply_update.assert_called_once_with(context, resource, update)
    assert (
        ListBalanceVersions(repository).execute(context, resource)
        == repository.list_versions.return_value
    )
    for usecase, args in [
        (UpdateDebtBalance(repository), (resource, update)),
        (ListBalanceVersions(repository), (resource,)),
    ]:
        with pytest.raises(TenantContextRequiredError):
            usecase.execute(None, *args)
    with pytest.raises(InvalidFinancialError):
        UpdateDebtBalance(repository).execute(TenantContext(context.tenant_id), resource, update)
