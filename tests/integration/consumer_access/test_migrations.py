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


def test_review_audit_migration_preserves_existing_events(world):
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [("audit", "0010_remove_auditevent_audit_valid_actor_and_more")]
    try:
        MigrationExecutor(connection).migrate(baseline)
        user = User.objects.create_user(uuid4().hex)
        record("auth.login", actor_id=user.id)
        before = list(AuditEvent.objects.order_by("id").values())
        MigrationExecutor(connection).migrate(leaves)
        assert list(AuditEvent.objects.order_by("id").values()) == before
        record("consumer.grant.consume", result="rate_limiter_unavailable")
        event = AuditEvent.objects.get(action="consumer.grant.consume")
        assert event.outcome == "FAILURE" and event.reason_code == "RATE_LIMITER_UNAVAILABLE"
        assert event.target_id is event.target_type is None
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT convalidated FROM pg_constraint WHERE conname='audit_valid_result'"
                )
                assert cursor.fetchone() == (True,)
    finally:
        MigrationExecutor(connection).migrate(leaves)
