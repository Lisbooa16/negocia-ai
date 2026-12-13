from django.db import migrations

LINKS = (
    (
        "negotiation_offerrevision",
        "neg_revision_session_fk",
        "tenant_id, customer_id, debt_id, session_id",
        "negotiation_negotiationsession",
        "tenant_id, customer_id, debt_id, id",
    ),
    (
        "negotiation_offerrevision",
        "neg_revision_previous_fk",
        "session_id, previous_revision_id",
        "negotiation_offerrevision",
        "session_id, id",
    ),
    (
        "negotiation_offerrevision",
        "neg_revision_policy_fk",
        "tenant_id, policy_id, policy_version_id",
        "policy_negotiationpolicyversion",
        "tenant_id, policy_id, id",
    ),
    (
        "negotiation_offerrevision",
        "neg_revision_balance_fk",
        "debt_id, balance_version",
        "debts_debtbalanceversion",
        "debt_id, version",
    ),
    (
        "negotiation_offeroption",
        "neg_option_revision_fk",
        "session_id, revision_id",
        "negotiation_offerrevision",
        "session_id, id",
    ),
    (
        "negotiation_negotiationsession",
        "neg_current_revision_fk",
        "id, current_revision_id",
        "negotiation_offerrevision",
        "session_id, id",
    ),
    (
        "negotiation_negotiationcommand",
        "neg_command_revision_fk",
        "session_id, revision_id",
        "negotiation_offerrevision",
        "session_id, id",
    ),
)


def forward(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute(
        "ALTER TABLE policy_negotiationpolicyversion ADD CONSTRAINT neg_policy_parent_unique UNIQUE (tenant_id, policy_id, id)"
    )
    for table, name, columns, parent, targets in LINKS:
        editor.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) REFERENCES {parent} ({targets}) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE"
        )
    for table in ["offerrevision", "offeroption"]:
        editor.execute(
            f"CREATE TRIGGER neg_{table}_immutable BEFORE UPDATE OR DELETE ON negotiation_{table} FOR EACH ROW EXECUTE FUNCTION neg_append_only()"
        )


def reverse(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for table in ["offerrevision", "offeroption"]:
        editor.execute(f"DROP TRIGGER neg_{table}_immutable ON negotiation_{table}")
    for table, name, *_ in reversed(LINKS):
        editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    editor.execute(
        "ALTER TABLE policy_negotiationpolicyversion DROP CONSTRAINT neg_policy_parent_unique"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("negotiation", "0005_offeroption_offerrevision_and_more"),
        ("audit", "0018_remove_auditevent_audit_valid_result_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
