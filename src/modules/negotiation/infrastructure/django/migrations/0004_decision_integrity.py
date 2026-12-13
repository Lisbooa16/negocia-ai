from django.db import migrations


def forward(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute("""
        ALTER TABLE policy_negotiationpolicyversion ADD CONSTRAINT neg_policy_version_scope_unique UNIQUE (tenant_id, id);
        ALTER TABLE negotiation_eligibilitydecision ADD CONSTRAINT neg_decision_session_fk
        FOREIGN KEY (tenant_id, customer_id, debt_id, session_id) REFERENCES negotiation_negotiationsession (tenant_id, customer_id, debt_id, id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE;
        ALTER TABLE negotiation_eligibilitydecision ADD CONSTRAINT neg_decision_actor_fk
        FOREIGN KEY (tenant_id, customer_id, actor_verification_id) REFERENCES consumer_access_consumerverification (tenant_id, customer_id, id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE;
        ALTER TABLE negotiation_eligibilitydecision ADD CONSTRAINT neg_decision_balance_fk
        FOREIGN KEY (debt_id, balance_version) REFERENCES debts_debtbalanceversion (debt_id, version) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE;
        ALTER TABLE negotiation_eligibilitydecision ADD CONSTRAINT neg_decision_policy_fk
        FOREIGN KEY (tenant_id, policy_version_id) REFERENCES policy_negotiationpolicyversion (tenant_id, id) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE;
        CREATE TRIGGER neg_decision_immutable BEFORE UPDATE OR DELETE ON negotiation_eligibilitydecision FOR EACH ROW EXECUTE FUNCTION neg_append_only();
    """)


def reverse(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute("DROP TRIGGER neg_decision_immutable ON negotiation_eligibilitydecision")
    for name in [
        "neg_decision_policy_fk",
        "neg_decision_balance_fk",
        "neg_decision_actor_fk",
        "neg_decision_session_fk",
    ]:
        editor.execute(f"ALTER TABLE negotiation_eligibilitydecision DROP CONSTRAINT {name}")

    editor.execute(
        "ALTER TABLE policy_negotiationpolicyversion DROP CONSTRAINT neg_policy_version_scope_unique"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("negotiation", "0003_eligibilitydecision"),
        ("audit", "0017_remove_auditevent_audit_valid_result_and_more"),
        ("policy", "0003_remove_negotiationpolicyversion_pv_publication_state_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
