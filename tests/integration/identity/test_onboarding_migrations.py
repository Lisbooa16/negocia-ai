from uuid import uuid4

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.infrastructure.django.models import Membership, User

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("legacy_email", ["", " old@EXAMPLE.com ", "old@example.com"])
def test_email_migration_preserves_identity_sessions_memberships_audit(world, legacy_email):
    a, _, users, _ = world
    user = users["ma"]
    password, username = user.password, user.username
    session = SessionStore()
    session["synthetic"] = "preserved"
    session.save()
    membership_ids = set(Membership.objects.values_list("id", flat=True))
    audit_ids = set(AuditEvent.objects.values_list("id", flat=True))
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old = [("identity", "0002_membership")]
    try:
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        apps.get_model("identity", "User").objects.filter(pk=user.pk).update(email=legacy_email)
        MigrationExecutor(connection).migrate(leaves)
        user.refresh_from_db()
        assert (user.email, user.username, user.password) == (
            legacy_email.strip().lower(),
            username,
            password,
        )
        assert set(Membership.objects.values_list("id", flat=True)) == membership_ids
        assert set(AuditEvent.objects.values_list("id", flat=True)) == audit_ids
        assert SessionStore(session.session_key).load() == {"synthetic": "preserved"}
        MigrationExecutor(connection).migrate(leaves)
        assert Membership.objects.filter(user=user, tenant_id=a.id).exists()
    finally:
        MigrationExecutor(connection).migrate(leaves)


@pytest.mark.parametrize(
    "emails",
    [
        (" Same@example.com ", "same@EXAMPLE.com"),
        ("unicode@exämple.com", ""),
    ],
)
def test_unsafe_legacy_emails_abort_without_overwriting_accounts(emails):
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old = [("identity", "0002_membership")]
    try:
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        old_user_model = apps.get_model("identity", "User")
        ids = [
            old_user_model.objects.create(username=uuid4().hex, email=email, password="!").pk
            for email in emails
        ]
        with pytest.raises(RuntimeError, match="operational"):
            MigrationExecutor(connection).migrate(leaves)
        assert list(
            old_user_model.objects.filter(pk__in=ids).order_by("pk").values_list("email", flat=True)
        ) == list(emails)
        # Test-only remediation; production requires verified ownership, never automatic selection.
        old_user_model.objects.filter(pk__in=ids).update(email="")
        MigrationExecutor(connection).migrate(leaves)
        assert User.objects.filter(pk__in=ids).count() == 2
    finally:
        MigrationExecutor(connection).migrate(leaves)
