from django.db import migrations

LINKS = (
    (
        "consumerverification",
        "cv_customer_scope_fk",
        "tenant_id, customer_id",
        "debts_customer",
        "tenant_id, id",
    ),
    (
        "consumergrant",
        "cg_verification_scope_fk",
        "tenant_id, customer_id, verification_id",
        "consumer_access_consumerverification",
        "tenant_id, customer_id, id",
    ),
    (
        "consumersession",
        "cs_grant_scope_fk",
        "tenant_id, customer_id, verification_id, grant_id",
        "consumer_access_consumergrant",
        "tenant_id, customer_id, verification_id, id",
    ),
)


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        for table, name, columns, parent, referenced in LINKS:
            schema_editor.execute(
                f"ALTER TABLE consumer_access_{table} ADD CONSTRAINT {name} "
                f"FOREIGN KEY ({columns}) REFERENCES {parent} ({referenced}) "
                "ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE"
            )
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Consumer composite integrity requires PostgreSQL")


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        for table, name, *_ in reversed(LINKS):
            schema_editor.execute(f"ALTER TABLE consumer_access_{table} DROP CONSTRAINT {name}")
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Consumer composite integrity requires PostgreSQL")


class Migration(migrations.Migration):
    dependencies = [
        ("consumer_access", "0001_initial"),
        ("debts", "0009_import_composite_fk"),
        ("audit", "0010_remove_auditevent_audit_valid_actor_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
