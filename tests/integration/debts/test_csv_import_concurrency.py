from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.exceptions import FinancialRelationshipError
from modules.debts.domain.import_errors import ImportFailureError
from modules.debts.infrastructure.django.models import (
    Debt,
    DebtBalanceVersion,
    ImportBatch,
    Portfolio,
)
from modules.debts.infrastructure.importers.csv_import_parser import CSVImportParser
from modules.debts.infrastructure.repositories.django_import_repository import (
    DjangoImportRepository,
)
from modules.debts.infrastructure.security.import_fingerprinter import fingerprint
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .balance_helpers import update
from .portfolio_helpers import create as portfolio
from .portfolio_helpers import creditor
from .test_csv_import_api import HEADER, ROW
from .test_portfolio_concurrency import wait_for_lock

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections required")


def prepare(tenant, actor, grouping, text=HEADER + ROW, key="import-001"):
    context = TenantContext(tenant.id, actor.pk)
    digest, version = fingerprint(context, grouping.id, text.encode())
    rows = CSVImportParser().parse(text.encode())
    return lambda: DjangoImportRepository().commit(context, grouping.id, key, digest, version, rows)


@pytest.mark.parametrize("mode", ["replay", "conflict", "new_key", "balance_update"])
def test_serialized_imports_with_lock_evidence(world, mode):
    a, _, users = world
    grouping = portfolio(a, creditor(a), users["ma"])
    first = prepare(a, users["ma"], grouping)
    second = prepare(
        a,
        users["ma"],
        grouping,
        text=HEADER + (ROW.replace("5500", "5600") if mode == "conflict" else ROW),
        key="other" if mode in ("new_key", "balance_update") else "import-001",
    )
    if mode == "balance_update":
        first()
    ready, pids = Event(), []

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                return second()
            except ImportFailureError as exc:
                return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if mode == "balance_update":
                update(a, users["ma"], Debt.objects.get())
            else:
                first()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
        result = future.result(20)
    if mode == "conflict":
        assert result == "idempotency_conflict"
    else:
        assert result.replayed == (mode not in ("new_key", "balance_update"))
    assert Debt.objects.count() == 1
    assert ImportBatch.objects.count() == (2 if mode in ("new_key", "balance_update") else 1)
    assert DebtBalanceVersion.objects.count() == (2 if mode == "balance_update" else 1)
    assert (
        AuditEvent.objects.filter(action="import.complete", outcome="SUCCESS").count()
        == ImportBatch.objects.count()
    )


@pytest.mark.parametrize(
    "change", ["suspension", "revocation", "demotion", "portfolio", "creditor"]
)
@pytest.mark.parametrize("winner", ["change", "import"])
def test_state_changes_serialize(world, change, winner):
    a, _, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent, users["ma"])
    operation = prepare(a, users["ma"], grouping)
    ready, pids = Event(), []

    def modify():
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if change == "suspension":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            elif change in ("revocation", "demotion"):
                Membership.objects.filter(user=users["ma"], tenant_id=a.id).update(
                    **({"status": "INACTIVE"} if change == "revocation" else {"role": "OPERATOR"})
                )
            elif change == "portfolio":
                Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")
            else:
                Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return operation() if winner == "change" else modify()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if winner == "import":
                operation()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
            if winner == "change":
                modify()
        if winner == "change":
            from modules.debts.domain.exceptions import InactivePortfolioCreditorError

            with pytest.raises(
                (AccessDeniedError, FinancialRelationshipError, InactivePortfolioCreditorError)
            ):
                future.result(20)
        else:
            future.result(20)
    assert Debt.objects.count() == ImportBatch.objects.count() == int(winner == "import")


def test_distinct_tenants_do_not_block(world):
    a, b, users = world
    ga, gb = portfolio(a, creditor(a)), portfolio(b, creditor(b))
    first, second = prepare(a, users["ma"], ga), prepare(b, users["mb"], gb)

    def worker():
        try:
            return second()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            first()
            assert not pool.submit(worker).result(10).replayed
    assert Debt.objects.count() == ImportBatch.objects.count() == 2


@pytest.mark.parametrize("kind", ["customer", "contract", "debt"])
@pytest.mark.parametrize("winner", ["manual", "import"])
def test_manual_creation_serializes(world, kind, winner):
    from modules.debts.domain.exceptions import (
        DuplicateContractError,
        DuplicateCustomerError,
        DuplicateDebtError,
    )
    from modules.debts.infrastructure.django.models import Contract, Customer
    from modules.identity.infrastructure.security.authorized_operation import authorized_operation

    from .conftest import create as create_customer
    from .financial_helpers import create_contract, create_debt

    a, _, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    customer = create_customer(a, users["ma"]) if kind != "customer" else None
    contract = create_contract(a, parent, customer, users["ma"]) if kind == "debt" else None
    operation = prepare(a, users["ma"], grouping)
    ready, pids = Event(), []

    def manual():
        try:
            with authorized_operation(users["ma"].pk, str(a.id), f"{kind}:create", write=True):
                if kind == "customer":
                    create_customer(a, users["ma"])
                elif kind == "contract":
                    create_contract(a, parent, customer, users["ma"])
                else:
                    create_debt(a, contract, grouping, users["ma"])
            return "created"
        except (DuplicateCustomerError, DuplicateContractError, DuplicateDebtError):
            return "duplicate"

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return operation() if winner == "manual" else manual()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            manual() if winner == "manual" else operation()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
        result = future.result(20)
    if winner == "import":
        assert result == "duplicate"
    else:
        assert not result.replayed
    assert Customer.objects.count() == Contract.objects.count() == Debt.objects.count() == 1
    assert DebtBalanceVersion.objects.count() == ImportBatch.objects.count() == 1
