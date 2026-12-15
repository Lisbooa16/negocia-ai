from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def forward(apps, schema_editor):
    account = apps.get_model("payments", "FinancialAccount")
    config = apps.get_model("payments", "FinancialConfiguration")
    for row in config.objects.order_by("version").iterator():
        owner, _ = account.objects.get_or_create(
            provider=row.provider,
            account=row.account,
            defaults={"tenant_id": row.tenant_id, "creditor_id": row.creditor_id},
        )
        if (owner.tenant_id, owner.creditor_id) != (row.tenant_id, row.creditor_id):
            raise ValueError("Conflicting historical receiver ownership; no automatic repair")
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("""
    ALTER TABLE payments_financialaccount ADD CONSTRAINT pay_receiver_creditor_fk
    FOREIGN KEY (tenant_id,creditor_id) REFERENCES tenancy_creditor(tenant_id,id) ON DELETE RESTRICT;
    ALTER TABLE payments_financialconfiguration ADD CONSTRAINT pay_config_receiver_fk
    FOREIGN KEY (tenant_id,creditor_id,provider,account)
    REFERENCES payments_financialaccount(tenant_id,creditor_id,provider,account) ON DELETE RESTRICT;
    CREATE TRIGGER pay_immutable BEFORE UPDATE OR DELETE ON payments_financialaccount
    FOR EACH ROW EXECUTE FUNCTION pay_immutable();
    """)


def reverse(apps, schema_editor):
    if apps.get_model("payments", "FinancialAccount").objects.exists():
        raise IrreversibleError("Receiver ownership exists; preserve financial configuration")
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
        ALTER TABLE payments_financialconfiguration DROP CONSTRAINT pay_config_receiver_fk;
        ALTER TABLE payments_financialaccount DROP CONSTRAINT pay_receiver_creditor_fk;
        DROP TRIGGER pay_immutable ON payments_financialaccount;
        """)


class Migration(migrations.Migration):
    dependencies = [("payments", "0006_financialaccount")]
    operations = [migrations.RunPython(forward, reverse)]
