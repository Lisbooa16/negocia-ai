from django.db import migrations


def forward(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        schema_editor.execute("""
            ALTER TABLE debts_portfolio
            ADD CONSTRAINT portfolio_tenant_creditor_fk
            FOREIGN KEY (tenant_id, creditor_id)
            REFERENCES tenancy_creditor (tenant_id, id)
            ON DELETE RESTRICT ON UPDATE RESTRICT
            NOT DEFERRABLE
        """)
    elif vendor != "sqlite":
        raise NotImplementedError("Portfolio composite integrity supports PostgreSQL only")


def reverse(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE debts_portfolio DROP CONSTRAINT portfolio_tenant_creditor_fk"
        )
    elif vendor != "sqlite":
        raise NotImplementedError("Portfolio composite integrity supports PostgreSQL only")


class Migration(migrations.Migration):
    dependencies = [
        ("debts", "0002_portfolio"),
        ("tenancy", "0002_creditor_creditor_tenant_id_unique"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
