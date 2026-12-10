from django.db import migrations


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE debts_importbatch ADD CONSTRAINT import_tenant_portfolio_fk "
            "FOREIGN KEY (tenant_id, creditor_id, portfolio_id) "
            "REFERENCES debts_portfolio (tenant_id, creditor_id, id) "
            "ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE"
        )
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Composite integrity requires PostgreSQL")


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE debts_importbatch DROP CONSTRAINT import_tenant_portfolio_fk"
        )
    elif schema_editor.connection.vendor != "sqlite":
        raise NotImplementedError("Composite integrity requires PostgreSQL")


class Migration(migrations.Migration):
    dependencies = [
        ("debts", "0008_importbatch"),
        ("audit", "0009_remove_auditevent_audit_valid_target_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
