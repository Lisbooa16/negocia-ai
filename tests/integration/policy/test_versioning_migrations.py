import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.infrastructure.django.models import Membership, User
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .helpers import create, creditor

pytestmark = pytest.mark.django_db(transaction=True)


def test_neg27_populated_drafts_upgrade_reverse_reapply_preserves_rows(world):
    a, _, users = world
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [
        ("policy", "0002_composite_foreign_keys"),
        ("audit", "0012_remove_auditevent_audit_valid_target_and_more"),
    ]
    try:
        MigrationExecutor(connection).migrate(baseline)
        root = create(a, users["ma"], creditor(a))
        models = [
            Tenant,
            Creditor,
            User,
            Membership,
            NegotiationPolicy,
            NegotiationPolicyVersion,
            AuditEvent,
        ]
        before = [list(model.objects.order_by("pk").values()) for model in models]
        session = SessionStore()
        session["synthetic"] = "preserved"
        session.save()

        def constraints():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT conname FROM pg_constraint WHERE connamespace=current_schema()::regnamespace"
                )
                return {row[0] for row in cursor.fetchall()}

        original = constraints()
        for _ in range(2):
            MigrationExecutor(connection).migrate(leaves)
            assert original <= constraints()
            assert before == [list(model.objects.order_by("pk").values()) for model in models]
            assert NegotiationPolicyVersion.objects.get(pk=root.latest_version.id).status == "DRAFT"
            assert SessionStore(session.session_key).load() == {"synthetic": "preserved"}
            MigrationExecutor(connection).migrate(leaves)
            MigrationExecutor(connection).migrate(baseline)
            assert before == [list(model.objects.order_by("pk").values()) for model in models]
    finally:
        MigrationExecutor(connection).migrate(leaves)
