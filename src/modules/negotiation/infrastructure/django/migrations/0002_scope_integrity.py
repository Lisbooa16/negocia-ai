from django.db import migrations

LINKS = (
    (
        "negotiation_negotiationsession",
        "neg_debt_scope_fk",
        "tenant_id, contract_id, debt_id",
        "debts_debt",
        "tenant_id, contract_id, id",
    ),
    (
        "negotiation_negotiationsession",
        "neg_contract_customer_fk",
        "tenant_id, customer_id, contract_id",
        "debts_contract",
        "tenant_id, customer_id, id",
    ),
    (
        "negotiation_negotiationsession",
        "neg_creator_scope_fk",
        "tenant_id, customer_id, actor_verification_id",
        "consumer_access_consumerverification",
        "tenant_id, customer_id, id",
    ),
    (
        "negotiation_negotiationevent",
        "neg_event_session_fk",
        "tenant_id, customer_id, debt_id, session_id",
        "negotiation_negotiationsession",
        "tenant_id, customer_id, debt_id, id",
    ),
    (
        "negotiation_negotiationevent",
        "neg_event_actor_fk",
        "tenant_id, customer_id, actor_verification_id",
        "consumer_access_consumerverification",
        "tenant_id, customer_id, id",
    ),
    (
        "negotiation_negotiationcommand",
        "neg_command_session_fk",
        "tenant_id, customer_id, debt_id, session_id",
        "negotiation_negotiationsession",
        "tenant_id, customer_id, debt_id, id",
    ),
)


def forward(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute(
        "ALTER TABLE debts_debt ADD CONSTRAINT neg_debt_contract_unique UNIQUE (tenant_id, contract_id, id)"
    )
    editor.execute(
        "ALTER TABLE debts_contract ADD CONSTRAINT neg_contract_customer_unique UNIQUE (tenant_id, customer_id, id)"
    )
    for table, name, columns, parent, targets in LINKS:
        editor.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) REFERENCES {parent} ({targets}) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE"
        )
    editor.execute("""
        CREATE FUNCTION neg_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'negotiation history is immutable' USING ERRCODE='23514', CONSTRAINT='neg_append_only'; END $$;
        CREATE TRIGGER neg_event_immutable BEFORE UPDATE OR DELETE ON negotiation_negotiationevent FOR EACH ROW EXECUTE FUNCTION neg_append_only();
        CREATE TRIGGER neg_command_immutable BEFORE UPDATE OR DELETE ON negotiation_negotiationcommand FOR EACH ROW EXECUTE FUNCTION neg_append_only();
    """)


def reverse(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute(
        "DROP TRIGGER neg_event_immutable ON negotiation_negotiationevent; DROP TRIGGER neg_command_immutable ON negotiation_negotiationcommand; DROP FUNCTION neg_append_only()"
    )
    for table, name, *_ in reversed(LINKS):
        editor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    editor.execute(
        "ALTER TABLE debts_contract DROP CONSTRAINT neg_contract_customer_unique; ALTER TABLE debts_debt DROP CONSTRAINT neg_debt_contract_unique"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("negotiation", "0001_initial"),
        ("debts", "0009_import_composite_fk"),
        ("consumer_access", "0004_audit_consumer_scope"),
        ("audit", "0015_remove_auditevent_audit_valid_target_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
