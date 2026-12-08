import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.infrastructure.django.models import Membership
from modules.tenancy.infrastructure.django.models import Creditor, Tenant


@pytest.mark.django_db(transaction=True)
def test_audit_migrations_preserve_populated_baseline(world):
    session = SessionStore()
    session["synthetic"] = "baseline"
    session.save()
    original = (Tenant.objects.count(), Creditor.objects.count(), Membership.objects.count())
    executor = MigrationExecutor(connection)
    leaf = executor.loader.graph.leaf_nodes("audit")
    try:
        executor.migrate([("audit", None)])
        assert "audit_auditevent" not in connection.introspection.table_names()
        executor = MigrationExecutor(connection)
        executor.migrate(leaf)
        assert (
            Tenant.objects.count(),
            Creditor.objects.count(),
            Membership.objects.count(),
        ) == original
        assert SessionStore(session.session_key).load() == {"synthetic": "baseline"}
        assert AuditEvent.objects.count() == 0
        MigrationExecutor(connection).migrate(leaf)
        assert AuditEvent.objects.count() == 0
    finally:
        MigrationExecutor(connection).migrate(leaf)
