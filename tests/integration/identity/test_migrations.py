from uuid import uuid4

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


@pytest.mark.django_db(transaction=True)
def test_additive_migration_preserves_existing_data():
    old = [("identity", "0001_initial"), ("tenancy", "0001_initial")]
    new = [("identity", "0002_membership"), ("tenancy", "0001_initial")]
    executor = MigrationExecutor(connection)
    executor.migrate(old)
    try:
        apps = executor.loader.project_state(old).apps
        tenant_id, creditor_id = uuid4(), uuid4()
        now = timezone.now()
        apps.get_model("tenancy", "Tenant").objects.create(
            id=tenant_id,
            name="Synthetic",
            slug="synthetic",
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
        apps.get_model("tenancy", "Creditor").objects.create(
            id=creditor_id,
            tenant_id=tenant_id,
            external_reference="bank",
            legal_name="Bank",
            display_name="",
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
        user = apps.get_model("identity", "User").objects.create(username="synthetic", password="!")
        executor = MigrationExecutor(connection)
        executor.migrate(new)
        apps = executor.loader.project_state(new).apps
        assert apps.get_model("tenancy", "Tenant").objects.get(pk=tenant_id).name == "Synthetic"
        assert (
            apps.get_model("tenancy", "Creditor").objects.get(pk=creditor_id).tenant_id == tenant_id
        )
        assert apps.get_model("identity", "User").objects.get(pk=user.pk).username == "synthetic"
        apps.get_model("identity", "Membership").objects.create(
            user_id=user.pk, tenant_id=tenant_id, role="MANAGER"
        )
        assert apps.get_model("identity", "Membership").objects.count() == 1
    finally:
        MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()
        )
