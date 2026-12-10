from django.db import migrations


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE audit_auditevent ADD CONSTRAINT audit_consumer_scope_fk "
            "FOREIGN KEY (tenant_id, consumer_actor_id, consumer_session_id) "
            "REFERENCES consumer_access_consumersession (tenant_id, customer_id, id) "
            "ON DELETE RESTRICT ON UPDATE RESTRICT NOT DEFERRABLE"
        )


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE audit_auditevent DROP CONSTRAINT audit_consumer_scope_fk"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("consumer_access", "0003_consumersession_cs_actor_scope_unique"),
        ("audit", "0010_remove_auditevent_audit_valid_actor_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
