from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.infrastructure.django.models import Invitation, Membership, User
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor as CreditorEntity
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)

pytestmark = pytest.mark.django_db(transaction=True)


def test_additive_migrations_preserve_populated_baseline(world):
    a, _, users = world
    # Baseline writes run with the new catalog, then are snapshotted before rollback.
    DjangoCreditorRepository().create(
        TenantContext(a.id), CreditorEntity.create(a.id, "synthetic", "Credor Exemplo")
    )
    Invitation.objects.create(
        tenant_id=a.id,
        invited_by=users["ma"],
        email="synthetic@example.com",
        role="OPERATOR",
        token_digest=uuid4().hex * 2,
        expires_at=timezone.now() + timedelta(days=1),
    )
    session = SessionStore()
    session["synthetic"] = "preserved"
    session.save()
    models = [Tenant, Creditor, User, Membership, Invitation, AuditEvent]
    before = [list(model.objects.order_by("pk").values()) for model in models]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(
            [("debts", None), ("audit", "0004_remove_auditevent_audit_valid_result_and_more")]
        )
        assert "debts_customer" not in connection.introspection.table_names()
        MigrationExecutor(connection).migrate(leaves)
        assert before == [list(model.objects.order_by("pk").values()) for model in models]
        assert SessionStore(session.session_key).load() == {"synthetic": "preserved"}
        MigrationExecutor(connection).migrate(leaves)
        assert before == [list(model.objects.order_by("pk").values()) for model in models]
    finally:
        MigrationExecutor(connection).migrate(leaves)
