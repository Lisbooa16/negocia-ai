from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.debts.application.ports.contract_repository import ContractFilters
from modules.debts.application.ports.debt_repository import DebtFilters
from modules.debts.application.use_cases.create_contract import CreateContract
from modules.debts.application.use_cases.create_debt import CreateDebt
from modules.debts.application.use_cases.get_contract import GetContract
from modules.debts.application.use_cases.get_debt import GetDebt
from modules.debts.application.use_cases.list_contracts import ListContracts
from modules.debts.application.use_cases.list_debts import ListDebts
from modules.debts.domain.balance_version import DebtBalanceVersion
from modules.debts.domain.contract import Contract
from modules.debts.domain.debt import Debt, DebtStatus
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.debts.domain.monetary_amount import MAX_AMOUNT, Currency, monetary_amount
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError


def debt(**kwargs):
    data = dict(
        tenant_id=uuid4(),
        creditor_id=uuid4(),
        contract_id=uuid4(),
        portfolio_id=uuid4(),
        external_reference="debt-001",
        original_amount=Decimal("5000.00"),
        outstanding_amount=Decimal("5500.00"),
        currency=Currency.BRL,
        due_date=date(2026, 8, 10),
    )
    data.update(kwargs)
    return Debt.create(**data)


@pytest.mark.parametrize(
    "value",
    [
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("-0.01"),
        Decimal("100.001"),
        Decimal("1.000"),
        Decimal("10000000000000000"),
        1,
        True,
        1.1,
        "1.00",
        None,
    ],
)
def test_invalid_money(value):
    with pytest.raises(InvalidFinancialError):
        monetary_amount(value)


@pytest.mark.parametrize("value", ["0.01", "1", "1500.50", "9999999999999999.99"])
def test_exact_money_independent_context(value):
    with localcontext() as ctx:
        ctx.prec = 2
        result = monetary_amount(Decimal(value), positive=True)
    assert result == Decimal(value)
    assert result.as_tuple().exponent == -2


def test_zero_only_allowed_for_nonpositive_requirement():
    assert monetary_amount(Decimal("0")) == Decimal("0.00")
    with pytest.raises(InvalidFinancialError):
        monetary_amount(Decimal("0"), positive=True)


@pytest.mark.parametrize("kind", ["contract", "debt", "snapshot"])
def test_frozen_and_private_repr(kind):
    row = debt()
    row = (
        Contract.create(row.tenant_id, row.creditor_id, uuid4(), "private-ref")
        if kind == "contract"
        else (DebtBalanceVersion.initial(row, 1) if kind == "snapshot" else row)
    )
    assert not hasattr(row, "__dict__")
    assert "private-ref" not in repr(row) and "5500" not in repr(row)
    with pytest.raises(FrozenInstanceError):
        row.tenant_id = uuid4()


@pytest.mark.parametrize("field", ["id", "tenant_id", "creditor_id", "contract_id", "portfolio_id"])
def test_debt_uuid(field):
    with pytest.raises(InvalidFinancialError):
        replace(debt(), **{field: "invalid"})


@pytest.mark.parametrize(
    "field,value",
    [
        ("due_date", datetime.now(UTC)),
        ("due_date", "2026-01-01"),
        ("currency", "USD"),
        ("currency", "BRL"),
        ("status", "OPEN"),
        ("balance_version", True),
        ("balance_version", 0),
        ("created_at", datetime.now()),
        ("updated_at", datetime(2000, 1, 1, tzinfo=UTC)),
        ("external_reference", ""),
        ("external_reference", "x" * 101),
        ("external_reference", "á"),
        ("external_reference", "x\n"),
        ("original_amount", Decimal("0")),
    ],
)
def test_debt_invalid_attributes(field, value):
    with pytest.raises(InvalidFinancialError):
        replace(debt(), **{field: value})


@pytest.mark.parametrize("due", [date(2000, 1, 1), date(2099, 1, 1)])
def test_initial_snapshot_and_dates(due):
    row = debt(due_date=due, outstanding_amount=MAX_AMOUNT)
    snap = DebtBalanceVersion.initial(row, 42)
    assert (
        snap.outstanding_amount,
        snap.currency,
        snap.status,
        snap.version,
        snap.occurred_at,
    ) == (row.outstanding_amount, row.currency, DebtStatus.OPEN, 1, row.created_at)
    assert row.balance_version == 1 and row.original_amount < row.outstanding_amount


@pytest.mark.parametrize(
    "status,amount,valid",
    [
        (DebtStatus.OPEN, "0", False),
        (DebtStatus.OPEN, "1", True),
        (DebtStatus.SETTLED, "0", True),
        (DebtStatus.SETTLED, "1", False),
        (DebtStatus.CANCELLED, "0", True),
        (DebtStatus.CANCELLED, "1", True),
        (DebtStatus.CANCELLED, "-1", False),
    ],
)
def test_future_state_invariants(status, amount, valid):
    if valid:
        assert replace(debt(), status=status, outstanding_amount=Decimal(amount)).status == status
    else:
        with pytest.raises(InvalidFinancialError):
            replace(debt(), status=status, outstanding_amount=Decimal(amount))


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 0),
        ("version", True),
        ("actor_id", True),
        ("actor_id", 0),
        ("actor_id", -1),
        ("source", "EXTERNAL"),
        ("occurred_at", datetime.now()),
        ("debt_id", "invalid"),
        ("external_update_reference", "bad reference"),
    ],
)
def test_invalid_snapshot(field, value):
    with pytest.raises(InvalidFinancialError):
        replace(DebtBalanceVersion.initial(debt(), None), **{field: value})


@pytest.mark.parametrize("value", ["", "x x", "é", "x\n", "x" * 101, 4])
def test_contract_reference(value):
    with pytest.raises(InvalidFinancialError):
        Contract.create(uuid4(), uuid4(), uuid4(), value)


def test_contract_normalization_and_timestamps():
    row = Contract.create(uuid4(), uuid4(), uuid4(), " CONTRACT-001 ")
    assert row.external_reference == "contract-001"
    for changes in [
        dict(id="bad"),
        dict(created_at=datetime.now()),
        dict(updated_at=row.created_at - timedelta(seconds=1)),
    ]:
        with pytest.raises(InvalidFinancialError):
            replace(row, **changes)


@pytest.mark.parametrize(
    "case,filters", [(ListContracts, ContractFilters()), (ListDebts, DebtFilters())]
)
@pytest.mark.parametrize("offset,limit", [(-1, 20), (True, 20), (0, 0), (0, 101), (0, True)])
def test_page_validation_before_port(case, filters, offset, limit):
    repo = Mock()
    with pytest.raises(InvalidFinancialError):
        case(repo).execute(TenantContext(uuid4()), filters, offset, limit)
    assert not repo.mock_calls


@pytest.mark.parametrize(
    "case", [GetContract, GetDebt, ListContracts, ListDebts, CreateContract, CreateDebt]
)
def test_context_required_before_port(case):
    repo = Mock()
    with pytest.raises(TenantContextRequiredError):
        if case == CreateContract:
            case(repo).execute(None, uuid4(), uuid4(), "ref")
        elif case == CreateDebt:
            case(repo).execute(
                None,
                uuid4(),
                uuid4(),
                "ref",
                Decimal("1"),
                Decimal("1"),
                Currency.BRL,
                date.today(),
            )
        elif case in (GetContract, GetDebt):
            case(repo).execute(None, uuid4())
        else:
            case(repo).execute(None)
    assert not repo.mock_calls


@pytest.mark.parametrize(
    "case,filters", [(ListContracts, ContractFilters()), (ListDebts, DebtFilters())]
)
def test_list_context_and_port_failure(case, filters):
    context = TenantContext(uuid4())
    repo = Mock()
    repo.list_page.side_effect = RuntimeError("port failure")
    with pytest.raises(RuntimeError):
        case(repo).execute(context, filters, 2, 3)
    repo.list_page.assert_called_once_with(context, filters, 2, 3)


@pytest.mark.parametrize(
    "filters",
    [
        lambda: ContractFilters(creditor_id="bad"),
        lambda: ContractFilters(customer_id="bad"),
        lambda: DebtFilters(status="OPEN"),
        lambda: DebtFilters(due_date_from=datetime.now(UTC)),
        lambda: DebtFilters(due_date_from=date(2027, 1, 1), due_date_to=date(2026, 1, 1)),
    ],
)
def test_invalid_filters(filters):
    with pytest.raises(InvalidFinancialError):
        filters()


@pytest.mark.parametrize("case", [GetContract, GetDebt])
def test_get_context_result_and_failure(case):
    context, resource = TenantContext(uuid4()), uuid4()
    repo = Mock()
    assert case(repo).execute(context, resource) is repo.get_by_id.return_value
    repo.get_by_id.assert_called_once_with(context, resource)
    repo.get_by_id.side_effect = RuntimeError("unavailable")
    with pytest.raises(RuntimeError):
        case(repo).execute(context, resource)


def test_create_contract_validates_and_propagates():
    repo = Mock()
    context = TenantContext(uuid4())
    parent, consumer = uuid4(), uuid4()
    assert (
        CreateContract(repo).execute(context, parent, consumer, " REF ") is repo.create.return_value
    )
    actual_context, row = repo.create.call_args.args
    assert actual_context is context and row.external_reference == "ref"
    assert row.customer_id == consumer and row.creditor_id == parent
    repo.reset_mock()
    with pytest.raises(InvalidFinancialError):
        CreateContract(repo).execute(context, "bad", consumer, "ref")
    assert not repo.mock_calls


def test_create_debt_validates_and_propagates():
    repo = Mock()
    context = TenantContext(uuid4())
    contract, portfolio = uuid4(), uuid4()
    args = [
        contract,
        portfolio,
        " REF ",
        Decimal("1"),
        Decimal("2"),
        Currency.BRL,
        date(2000, 1, 1),
    ]
    assert CreateDebt(repo).execute(context, *args) is repo.create_with_initial_version.return_value
    repo.create_with_initial_version.assert_called_once_with(
        context,
        contract,
        portfolio,
        "ref",
        Decimal("1.00"),
        Decimal("2.00"),
        Currency.BRL,
        date(2000, 1, 1),
    )
    repo.reset_mock()
    for position, value in [
        (0, "bad"),
        (2, "bad ref"),
        (3, 1),
        (4, Decimal("0")),
        (5, "BRL"),
        (6, datetime.now(UTC)),
    ]:
        invalid = args.copy()
        invalid[position] = value
        with pytest.raises(InvalidFinancialError):
            CreateDebt(repo).execute(context, *invalid)
        assert not repo.mock_calls
