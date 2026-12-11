from uuid import uuid4

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.consumer_access.infrastructure.django.models import (
    ConsumerGrant,
    ConsumerSession,
    ConsumerVerification,
)
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    CustomerCPFKey,
    Debt,
    DebtBalanceVersion,
    ImportBatch,
    Portfolio,
)
from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.consumer_access.conftest import issue
from tests.integration.debts.financial_helpers import create_debt, setup

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_neg25_upgrade_reverse_reapply_preserves_all_records(world):
    a, _, users = world
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [("policy", None), ("audit", "0011_remove_auditevent_audit_valid_result_and_more")]
    try:
        MigrationExecutor(connection).migrate(baseline)
        parent, consumer, grouping, contract = setup(a, users["ma"])
        create_debt(a, contract, grouping, users["ma"])
        customer = Customer.objects.get(pk=consumer.id)
        _, token = issue(a, customer)
        DjangoConsumerAccessStore().exchange(token)
        now = timezone.now()
        ImportBatch.objects.create(
            id=uuid4(),
            tenant_id=a.id,
            creditor_id=parent.id,
            portfolio_id=grouping.id,
            idempotency_key="synthetic",
            content_fingerprint="a" * 64,
            fingerprint_key_version="v1",
            actor_id=users["ma"].pk,
            created_at=now,
            completed_at=now,
            total_rows=1,
            customers_created=0,
            customers_reused=1,
            contracts_created=0,
            contracts_reused=1,
            debts_created=0,
            debts_skipped=1,
        )
        session = SessionStore()
        session["synthetic"] = "preserved"
        session.save()
        models = [
            Tenant,
            Creditor,
            Customer,
            CustomerCPFKey,
            Portfolio,
            Contract,
            Debt,
            DebtBalanceVersion,
            ImportBatch,
            User,
            Membership,
            AuditEvent,
            ConsumerVerification,
            ConsumerGrant,
            ConsumerSession,
        ]
        before = [list(model.objects.order_by("pk").values()) for model in models]

        def foreign_keys():
            if connection.vendor != "postgresql":
                return set()
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT conname FROM pg_constraint WHERE contype='f' AND connamespace=current_schema()::regnamespace"
                )
                return {r[0] for r in cursor.fetchall()}

        original_keys = foreign_keys()
        for _ in range(2):
            MigrationExecutor(connection).migrate(leaves)
            assert original_keys <= foreign_keys()
            assert before == [list(model.objects.order_by("pk").values()) for model in models]
            assert SessionStore(session.session_key).load() == {"synthetic": "preserved"}
            MigrationExecutor(connection).migrate(leaves)
            MigrationExecutor(connection).migrate(baseline)
            assert before == [list(model.objects.order_by("pk").values()) for model in models]
            assert "policy_negotiationpolicy" not in connection.introspection.table_names()
    finally:
        MigrationExecutor(connection).migrate(leaves)
