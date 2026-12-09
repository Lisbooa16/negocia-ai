from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from django.db import connection, connections, transaction

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.domain.exceptions import (
    DuplicateContractError,
    DuplicateDebtError,
    FinancialRelationshipError,
    InactivePortfolioCreditorError,
)
from modules.debts.infrastructure.django.models import Contract, Debt, DebtBalanceVersion, Portfolio
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .financial_helpers import create_contract, create_debt, setup
from .test_portfolio_concurrency import wait_for_lock

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Independent PostgreSQL connections required")


@pytest.mark.parametrize("kind", ["contract", "debt"])
@pytest.mark.parametrize("mode", ["same_creditor", "distinct_creditors", "distinct_tenants"])
def test_unique_races(world, kind, mode):
    a, b, users = world
    first = setup(a)
    if mode == "same_creditor":
        second = first
    elif mode == "distinct_tenants":
        second = setup(b)
    else:
        from .portfolio_helpers import create, creditor

        parent = creditor(a)
        second = (parent, first[1], create(a, parent), create_contract(a, parent, first[1]))
    barrier = Barrier(2)

    def run(tenant, actor, resources):
        try:
            barrier.wait(10)
            with authorized_operation(actor.pk, str(tenant.id), kind + ":create", write=True):
                if kind == "contract":
                    create_contract(tenant, resources[0], resources[1], actor, "race")
                else:
                    create_debt(tenant, resources[3], resources[2], actor, "race")
            return "success"
        except (DuplicateContractError, DuplicateDebtError):
            return "duplicate"
        finally:
            connections.close_all()

    before = AuditEvent.objects.filter(action=kind + ".create", outcome="SUCCESS").count()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(run, a, users["ma"], first),
            pool.submit(
                run,
                b if mode == "distinct_tenants" else a,
                users["mb"] if mode == "distinct_tenants" else users["ma"],
                second,
            ),
        ]
        results = sorted(f.result(20) for f in futures)
    expected = 1 if mode == "same_creditor" else 2
    assert results == (["duplicate", "success"] if expected == 1 else ["success", "success"])
    model = Contract if kind == "contract" else Debt
    assert model.objects.filter(external_reference="race").count() == expected
    assert (
        AuditEvent.objects.filter(action=kind + ".create", outcome="SUCCESS").count()
        == before + expected
    )
    if kind == "debt":
        assert DebtBalanceVersion.objects.count() == expected


@pytest.mark.parametrize(
    "kind,change",
    [
        (kind, change)
        for kind in ("contract", "debt")
        for change in ("creditor", "suspension", "revocation", "demotion")
    ]
    + [("debt", "portfolio")],
)
@pytest.mark.parametrize("winner", ["change", "creation"])
def test_status_commit_orders(world, kind, change, winner):
    a, _, users = world
    resources = setup(a)
    ready = Event()
    pids = []

    def creation():
        with authorized_operation(users["ma"].pk, str(a.id), kind + ":create", write=True):
            if kind == "contract":
                return create_contract(a, resources[0], resources[1], users["ma"], "ordered")
            return create_debt(a, resources[3], resources[2], users["ma"], "ordered")

    def modify():
        # Same Tenant-first protocol as administrative writers; isolate the commit ordering.
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if change == "creditor":
                Creditor.objects.filter(pk=resources[0].id).update(status="INACTIVE")
            elif change == "portfolio":
                Portfolio.objects.filter(pk=resources[2].id).update(status="INACTIVE")
            elif change == "suspension":
                Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
            else:
                Membership.objects.filter(tenant_id=a.id, user=users["ma"]).update(
                    **({"status": "INACTIVE"} if change == "revocation" else {"role": "OPERATOR"})
                )

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return creation() if winner == "change" else modify()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(pk=a.id)
            if winner == "creation":
                creation()
            future = pool.submit(worker)
            assert ready.wait(10)
            wait_for_lock(pids[0])
            if winner == "change":
                modify()
        if winner == "change":
            with pytest.raises(
                (AccessDeniedError, FinancialRelationshipError, InactivePortfolioCreditorError)
            ):
                future.result(20)
        else:
            future.result(20)
    model = Contract if kind == "contract" else Debt
    assert model.objects.filter(external_reference="ordered").count() == int(winner == "creation")
    if kind == "debt":
        assert DebtBalanceVersion.objects.count() == int(winner == "creation")
