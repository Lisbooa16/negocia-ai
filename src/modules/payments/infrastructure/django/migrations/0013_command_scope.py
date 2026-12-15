from django.db import migrations


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
        CREATE FUNCTION pay_command_scope() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
         IF NOT EXISTS(SELECT 1 FROM payments_paymentcharge c WHERE c.id=NEW.charge_id
         AND c.tenant_id=NEW.tenant_id AND c.customer_id=NEW.customer_id
         AND c.installment_id=NEW.installment_id)
         THEN RAISE EXCEPTION 'payment command scope mismatch' USING ERRCODE='23514'; END IF;
         RETURN NEW;
        END $$;
        CREATE TRIGGER pay_command_scope BEFORE INSERT ON payments_paymentcommand
        FOR EACH ROW EXECUTE FUNCTION pay_command_scope();
        """)


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP FUNCTION pay_command_scope() CASCADE")


class Migration(migrations.Migration):
    dependencies = [("payments", "0012_delivery_integrity")]
    operations = [migrations.RunPython(forward, reverse)]
