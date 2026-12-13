from django.db import migrations


def forward(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(
            "ALTER TABLE negotiation_negotiationevent ADD CONSTRAINT neg_event_revision_fk FOREIGN KEY (session_id, revision_id) REFERENCES negotiation_offerrevision (session_id, id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE"
        )


def reverse(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(
            "ALTER TABLE negotiation_negotiationevent DROP CONSTRAINT neg_event_revision_fk"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("negotiation", "0009_remove_negotiationcommand_neg_command_operation_and_more")
    ]
    operations = [migrations.RunPython(forward, reverse)]
