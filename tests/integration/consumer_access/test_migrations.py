from uuid import uuid4

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.service import record
from modules.consumer_access.infrastructure.django.models import ConsumerVerification
from modules.debts.infrastructure.django.models import (
    Contract,
    Customer,
    Debt,
    DebtBalanceVersion,
    Portfolio,
)
from modules.identity.infrastructure.django.models import User
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .conftest import debt

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_neg24_upgrade_preserves_data_and_backfills_actor_types(world):
    a, _, a1, *_ = world
    debt(a, a1)
    user = User.objects.create_user(uuid4().hex)
    record("auth.login", actor_id=user.id)
    record("auth.login", actor_ref="synthetic-declared", result="rejected")
    record("auth.login", result="rejected")
    session = SessionStore()
    session["synthetic"] = "staff-session"
    session.save()
    models = [Tenant, Creditor, Customer, Portfolio, Contract, Debt, DebtBalanceVersion, User]
    original = [list(model.objects.order_by("pk").values()) for model in models]
    events = list(AuditEvent.objects.order_by("id").values())
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [
        ("consumer_access", None),
        ("audit", "0009_remove_auditevent_audit_valid_target_and_more"),
    ]
    try:
        executor = MigrationExecutor(connection)
        executor.migrate(baseline)
        old = executor.loader.project_state(
            [("audit", "0009_remove_auditevent_audit_valid_target_and_more")]
        ).apps
        legacy = list(old.get_model("audit", "AuditEvent").objects.order_by("id").values())
        assert legacy == [
            {
                k: v
                for k, v in e.items()
                if k not in {"actor_kind", "consumer_actor_id", "consumer_session_id"}
            }
            for e in events
        ]
        assert "consumer_access_consumerverification" not in connection.introspection.table_names()
        MigrationExecutor(connection).migrate(leaves)
        assert original == [list(model.objects.order_by("pk").values()) for model in models]
        assert list(AuditEvent.objects.order_by("id").values()) == events
        assert {e["actor_kind"] for e in events} >= {"STAFF", "DECLARED", "ANONYMOUS"}
        assert SessionStore(session.session_key).load() == {"synthetic": "staff-session"}
        assert not ConsumerVerification.objects.exists()
        MigrationExecutor(connection).migrate(leaves)
    finally:
        MigrationExecutor(connection).migrate(leaves)
