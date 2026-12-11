from django.db import migrations


def forward(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute("""
    CREATE FUNCTION neg_session_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'session deletion forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';
      END IF;
      IF ROW(NEW.tenant_id,NEW.customer_id,NEW.debt_id,NEW.contract_id,NEW.opened_at,NEW.expires_at,NEW.channel,NEW.actor_verification_id)
         IS DISTINCT FROM ROW(OLD.tenant_id,OLD.customer_id,OLD.debt_id,OLD.contract_id,OLD.opened_at,OLD.expires_at,OLD.channel,OLD.actor_verification_id)
         OR NEW.updated_at < OLD.updated_at OR NEW.event_seq < OLD.event_seq THEN
        RAISE EXCEPTION 'session identity and clock invariant' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';
      END IF;
      IF NEW.status IS DISTINCT FROM OLD.status OR NEW.version IS DISTINCT FROM OLD.version THEN
        IF NEW.version <> OLD.version + 1 OR OLD.status NOT IN ('OPEN','ELIGIBILITY_CHECKED','OFFER_GENERATED','NEGOTIATING')
           OR NOT (NEW.status IN ('CLOSED','EXPIRED')
                   OR (OLD.status='OPEN' AND NEW.status='ELIGIBILITY_CHECKED')
                   OR (OLD.status='ELIGIBILITY_CHECKED' AND NEW.status='OFFER_GENERATED')
                   OR (OLD.status='OFFER_GENERATED' AND NEW.status IN ('OFFER_GENERATED','NEGOTIATING'))
                   OR (OLD.status='NEGOTIATING' AND NEW.status='NEGOTIATING')) THEN
          RAISE EXCEPTION 'session transition forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER neg_session_lifecycle BEFORE UPDATE OR DELETE ON negotiation_negotiationsession
    FOR EACH ROW EXECUTE FUNCTION neg_session_lifecycle();
    """)


def reverse(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(
            "DROP TRIGGER neg_session_lifecycle ON negotiation_negotiationsession; DROP FUNCTION neg_session_lifecycle()"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("negotiation", "0007_remove_negotiationcommand_neg_command_operation_and_more")
    ]
    operations = [migrations.RunPython(forward, reverse)]
