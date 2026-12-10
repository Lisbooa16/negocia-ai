import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    CustomerCPFKey,
    Debt,
    DebtBalanceVersion,
    Portfolio,
)
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .balance_helpers import update
from .financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "status,amount,reason",
    [("SETTLED", "0", "SETTLEMENT_CONFIRMED"), ("CANCELLED", None, "INVALID_DEBT")],
)
def test_initial_open_migration_preserves_terminal_updates(world, status, amount, reason):
    a, _, users = world
    resources = setup(a, users["ma"])
    debt = create_debt(a, resources[3], resources[2], users["ma"])
    update(a, users["ma"], debt, status=status, outstanding_amount=amount, reason_code=reason)
    models = [Debt, DebtBalanceVersion, AuditEvent]
    before = [list(model.objects.order_by("pk").values()) for model in models]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    baseline = [("debts", "0006_remove_debtbalanceversion_balance_source_valid_and_more")]
    try:
        executor.migrate(baseline)
        assert before == [list(model.objects.order_by("pk").values()) for model in models]
        MigrationExecutor(connection).migrate(leaves)
        assert before == [list(model.objects.order_by("pk").values()) for model in models]
        assert DebtBalanceVersion.objects.get(debt_id=debt.id, version=1).status == "OPEN"
        assert DebtBalanceVersion.objects.get(debt_id=debt.id, version=2).status == status
    finally:
        MigrationExecutor(connection).migrate(leaves)


def test_populated_neg23_roundtrip(world):
    a, _, users = world
    resources = setup(a, users["ma"])
    debt = create_debt(a, resources[3], resources[2], users["ma"])
    preserved = [Tenant, Creditor, Customer, CustomerCPFKey, Portfolio, Contract, Debt, AuditEvent]
    before = [list(model.objects.order_by("pk").values()) for model in preserved]
    initial = DebtBalanceVersion.objects.values().get(debt_id=debt.id)
    old_fields = set(initial) - {"previous_status", "previous_outstanding_amount", "reason_code"}
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    baseline = [
        ("debts", "0005_financial_composite_fks"),
        ("audit", "0007_remove_auditevent_audit_valid_result_and_more"),
    ]
    try:
        for _ in range(2):
            executor = MigrationExecutor(connection)
            executor.migrate(baseline)
            state = executor.loader.project_state(baseline).apps
            old = (
                state.get_model("debts", "DebtBalanceVersion").objects.values().get(debt_id=debt.id)
            )
            assert old == {key: initial[key] for key in old_fields}
            assert before == [list(model.objects.order_by("pk").values()) for model in preserved]
            MigrationExecutor(connection).migrate(leaves)
            assert DebtBalanceVersion.objects.values().get(debt_id=debt.id) == initial
            assert before == [list(model.objects.order_by("pk").values()) for model in preserved]
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT count(*) FROM pg_constraint WHERE conname IN ('portfolio_tenant_creditor_fk','contract_tenant_creditor_fk','contract_tenant_customer_fk','debt_tenant_creditor_fk','debt_tenant_contract_fk','debt_tenant_portfolio_fk','balance_tenant_debt_fk') AND convalidated AND NOT condeferrable"
                    )
                    assert cursor.fetchone() == (7,)
    finally:
        MigrationExecutor(connection).migrate(leaves)
