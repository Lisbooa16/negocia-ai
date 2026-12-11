from django.db import migrations

CONSTRAINTS = (
    (
        "policy_negotiationpolicy",
        "policy_tenant_creditor_fk",
        "tenant_id, creditor_id",
        "tenancy_creditor",
        "tenant_id, id",
    ),
    (
        "policy_negotiationpolicy",
        "policy_tenant_creditor_portfolio_fk",
        "tenant_id, creditor_id, portfolio_id",
        "debts_portfolio",
        "tenant_id, creditor_id, id",
    ),
    (
        "policy_negotiationpolicyversion",
        "policy_version_tenant_policy_fk",
        "tenant_id, policy_id",
        "policy_negotiationpolicy",
        "tenant_id, id",
    ),
)


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        for table, name, columns, parent, keys in CONSTRAINTS:
            schema_editor.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
                f"REFERENCES {parent} ({keys}) MATCH SIMPLE "
                "ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE"
            )
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Composite integrity requires PostgreSQL")


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        for table, name, *_ in reversed(CONSTRAINTS):
            schema_editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Composite integrity requires PostgreSQL")


class Migration(migrations.Migration):
    dependencies = [("policy", "0001_initial"), ("debts", "0009_import_composite_fk")]
    operations = [migrations.RunPython(forward, reverse)]
