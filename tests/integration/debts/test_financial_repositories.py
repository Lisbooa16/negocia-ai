from uuid import uuid4

import pytest

from modules.debts.application.ports.contract_repository import ContractFilters
from modules.debts.application.ports.debt_repository import DebtFilters
from modules.debts.domain.contract import Contract
from modules.debts.domain.exceptions import (
    ContractNotFoundError,
    DebtNotFoundError,
    InvalidFinancialError,
)
from modules.debts.infrastructure.repositories.django_contract_repository import (
    DjangoContractRepository,
)
from modules.debts.infrastructure.repositories.django_debt_repository import DjangoDebtRepository
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError, TenantScopeViolationError

from .financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["contract", "debt"])
def test_scoped_reference_and_pages(world, kind):
    a, b, _ = world
    resources = setup(a)
    row = resources[3] if kind == "contract" else create_debt(a, resources[3], resources[2])
    repo = DjangoContractRepository() if kind == "contract" else DjangoDebtRepository()
    missing = ContractNotFoundError if kind == "contract" else DebtNotFoundError
    context = TenantContext(a.id)
    assert (
        repo.get_by_external_reference(
            context, resources[0].id, " " + row.external_reference.upper() + " "
        )
        == row
    )
    for scope in (context, TenantContext(b.id)):
        with pytest.raises(missing):
            repo.get_by_external_reference(scope, resources[0].id, "missing")
    with pytest.raises(missing):
        repo.get_by_id(TenantContext(b.id), row.id)
    with pytest.raises(missing):
        repo.get_by_id(context, "bad")
    with pytest.raises(missing):
        repo.get_by_id(context, uuid4())
    filters = ContractFilters if kind == "contract" else DebtFilters
    assert repo.list_page(
        context, filters(creditor_id=resources[0].id, customer_id=resources[1].id), 0, 20
    ).results == (row,)
    assert repo.list_page(TenantContext(b.id), filters(), 0, 20).count == 0
    with pytest.raises(InvalidFinancialError):
        repo.list_page(context, filters(), -1, 20)


@pytest.mark.parametrize(
    "repository,filters",
    [(DjangoContractRepository, ContractFilters), (DjangoDebtRepository, DebtFilters)],
)
def test_adapter_rejects_missing_context_without_sql(
    repository, filters, django_assert_num_queries
):
    repo = repository()
    with django_assert_num_queries(0):
        with pytest.raises(TenantContextRequiredError):
            repo.get_by_id(None, uuid4())
        with pytest.raises(TenantContextRequiredError):
            repo.get_by_external_reference(None, uuid4(), "ref")
        with pytest.raises(TenantContextRequiredError):
            repo.list_page(None, filters(), 0, 20)


def test_contract_cannot_persist_external_scope(world, django_assert_num_queries):
    a, b, _ = world
    repo = DjangoContractRepository()
    row = Contract.create(b.id, uuid4(), uuid4(), "ref")
    with django_assert_num_queries(0), pytest.raises(TenantScopeViolationError):
        repo.create(TenantContext(a.id), row)
