from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.debts.application.ports.portfolio_repository import PortfolioFilters
from modules.debts.application.use_cases.create_portfolio import CreatePortfolio
from modules.debts.application.use_cases.get_portfolio import GetPortfolio
from modules.debts.application.use_cases.list_portfolios import ListPortfolios
from modules.debts.application.use_cases.update_portfolio import UpdatePortfolio
from modules.debts.domain.exceptions import DuplicatePortfolioError, InvalidPortfolioError
from modules.debts.domain.portfolio import Portfolio, PortfolioStatus
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError, TenantContextRequiredError


def portfolio():
    return Portfolio.create(uuid4(), uuid4(), " PORTFOLIO-001 ", " Carteira de crédito Á ")


def test_immutable_normalized_private_and_idempotent():
    row = portfolio()
    assert row.name == "Carteira de crédito Á"
    assert row.external_reference == "portfolio-001"
    assert row.status == PortfolioStatus.ACTIVE
    assert row.name not in repr(row) and row.external_reference not in repr(row)
    assert row.update(name=" Carteira de crédito Á ", status=PortfolioStatus.ACTIVE) is row
    for attribute in ("tenant_id", "creditor_id", "external_reference"):
        with pytest.raises(FrozenInstanceError):
            setattr(row, attribute, uuid4())
    changed = row.update(name="Outro", status=PortfolioStatus.INACTIVE)
    assert changed.name == "Outro" and changed.status == PortfolioStatus.INACTIVE
    assert changed.updated_at >= row.updated_at
    for attribute in ("id", "tenant_id", "creditor_id", "external_reference", "created_at"):
        assert getattr(row, attribute) == getattr(changed, attribute)
    assert changed.update(status=PortfolioStatus.INACTIVE) is changed
    assert changed.update(status=PortfolioStatus.ACTIVE).status == PortfolioStatus.ACTIVE


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "uuid"},
        {"tenant_id": None},
        {"creditor_id": "uuid"},
        {"name": ""},
        {"name": " "},
        {"name": "a" * 256},
        {"name": 1},
        *[{"name": "Nome" + c} for c in ("\n", "\x00", "\u202e", "\ud800")],
        *[
            {"external_reference": v}
            for v in (None, 1, "", " ", "a b", "a/", "a" * 101, "á", "ß", "a\n", "_a", "a\x00")
        ],
        {"status": "ARCHIVED"},
        {"status": None},
        {"created_at": datetime(2026, 1, 1)},
        {"updated_at": "now"},
        {"updated_at": datetime(2000, 1, 1, tzinfo=UTC)},
        {"created_at": datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=3)))},
    ],
)
def test_validation(changes):
    with pytest.raises(InvalidPortfolioError):
        replace(portfolio(), **changes)


def test_use_cases_scope_and_validation():
    repository = Mock()
    context, creditor_id = TenantContext(uuid4()), uuid4()
    CreatePortfolio(repository).execute(context, creditor_id, " REF-1 ", " Carteira ")
    row = repository.create.call_args.args[1]
    assert (row.tenant_id, row.creditor_id, row.name, row.external_reference) == (
        context.tenant_id,
        creditor_id,
        "Carteira",
        "ref-1",
    )
    assert GetPortfolio(repository).execute(context, row.id) == repository.get_by_id.return_value
    repository.get_by_id.assert_called_once_with(context, row.id)
    filters = PortfolioFilters(creditor_id, PortfolioStatus.ACTIVE)
    ListPortfolios(repository).execute(context, filters, 2, 3)
    repository.list_page.assert_called_once_with(context, filters, 2, 3)
    UpdatePortfolio(repository).execute(context, row.id, " Nome ", PortfolioStatus.INACTIVE)
    repository.update.assert_called_once_with(context, row.id, "Nome", PortfolioStatus.INACTIVE)
    for error in (DuplicatePortfolioError(), RuntimeError("persistence")):
        repository.create.side_effect = error
        with pytest.raises(type(error)):
            CreatePortfolio(repository).execute(context, creditor_id, "ref", "Nome")


@pytest.mark.parametrize("context", [None, "tenant", uuid4()])
@pytest.mark.parametrize(
    "operation",
    [
        lambda r, c: CreatePortfolio(r).execute(c, uuid4(), "ref", "Nome"),
        lambda r, c: GetPortfolio(r).execute(c, uuid4()),
        lambda r, c: ListPortfolios(r).execute(c),
        lambda r, c: UpdatePortfolio(r).execute(c, uuid4(), "Nome"),
    ],
)
def test_context_before_ports(context, operation):
    repository = Mock()
    with pytest.raises(
        TenantContextRequiredError if context is None else InvalidTenantContextError
    ):
        operation(repository, context)
    assert not repository.mock_calls


@pytest.mark.parametrize("offset,limit", [(-1, 20), (0, 0), (0, 101), (True, 20), (0, 1.5)])
def test_invalid_pagination(offset, limit):
    repository = Mock()
    with pytest.raises(InvalidPortfolioError):
        ListPortfolios(repository).execute(TenantContext(uuid4()), offset=offset, limit=limit)
    assert not repository.mock_calls


@pytest.mark.parametrize("filters", [{"creditor_id": "bad"}, {"status": "ARCHIVED"}])
def test_invalid_filters(filters):
    with pytest.raises(InvalidPortfolioError):
        PortfolioFilters(**filters)


@pytest.mark.parametrize("changes", [{}, {"name": " "}, {"status": "ARCHIVED"}])
def test_invalid_update_before_port(changes):
    repository = Mock()
    with pytest.raises(InvalidPortfolioError):
        UpdatePortfolio(repository).execute(TenantContext(uuid4()), uuid4(), **changes)
    assert not repository.mock_calls
