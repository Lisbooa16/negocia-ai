from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Customer, CustomerCPFKey, Portfolio
from modules.identity.infrastructure.django.models import Invitation, Membership, User
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .conftest import create as create_customer
from .portfolio_helpers import create as portfolio
from .portfolio_helpers import creditor

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_neg22_roundtrip_and_composite_fks(world):
    a, _, users = world
    portfolio(a, creditor(a))
    create_customer(a, users["ma"])
    Invitation.objects.create(
        tenant_id=a.id,
        invited_by=users["ma"],
        email="fixture@example.com",
        role="OPERATOR",
        token_digest=uuid4().hex * 2,
        expires_at=timezone.now() + timedelta(days=1),
    )
    session = SessionStore()
    session["fixture"] = "preserved"
    session.save()
    models = [
        Tenant,
        Creditor,
        Customer,
        CustomerCPFKey,
        Portfolio,
        User,
        Membership,
        Invitation,
        AuditEvent,
        Portfolio,
    ]
    before = [list(m.objects.order_by("pk").values()) for m in models]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    baseline = [
        ("debts", "0003_portfolio_composite_fk"),
        ("tenancy", "0002_creditor_creditor_tenant_id_unique"),
        ("audit", "0006_remove_auditevent_audit_valid_result_and_more"),
    ]
    try:
        executor.migrate(baseline)
        assert "debts_contract" not in connection.introspection.table_names()
        assert before == [list(m.objects.order_by("pk").values()) for m in models]
        for _ in range(2):
            MigrationExecutor(connection).migrate(leaves)
            assert before == [list(m.objects.order_by("pk").values()) for m in models]
            assert SessionStore(session.session_key).load() == {"fixture": "preserved"}
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT convalidated FROM pg_constraint WHERE conname='portfolio_tenant_creditor_fk'"
                    )
                    assert cursor.fetchone() == (True,)
                    cursor.execute(
                        "SELECT count(*) FROM pg_constraint WHERE conname IN ('contract_tenant_creditor_fk','contract_tenant_customer_fk','debt_tenant_creditor_fk','debt_tenant_contract_fk','debt_tenant_portfolio_fk','balance_tenant_debt_fk') AND convalidated AND NOT condeferrable"
                    )
                    assert cursor.fetchone() == (6,)
            MigrationExecutor(connection).migrate(baseline)
    finally:
        MigrationExecutor(connection).migrate(leaves)
