from django.db import migrations


def forward(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(FORWARD)


def reverse(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute(REVERSE)


FORWARD = "\n    CREATE OR REPLACE FUNCTION neg_session_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $$\n    BEGIN\n      IF TG_OP = 'DELETE' THEN\n        RAISE EXCEPTION 'session deletion forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n      END IF;\n      IF ROW(NEW.tenant_id,NEW.customer_id,NEW.debt_id,NEW.contract_id,NEW.opened_at,NEW.expires_at,NEW.channel,NEW.actor_verification_id)\n         IS DISTINCT FROM ROW(OLD.tenant_id,OLD.customer_id,OLD.debt_id,OLD.contract_id,OLD.opened_at,OLD.expires_at,OLD.channel,OLD.actor_verification_id)\n         OR NEW.updated_at < OLD.updated_at OR NEW.event_seq < OLD.event_seq THEN\n        RAISE EXCEPTION 'session identity and clock invariant' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n      END IF;\n      IF NEW.status IS DISTINCT FROM OLD.status OR NEW.version IS DISTINCT FROM OLD.version THEN\n        IF NEW.version <> OLD.version + 1 OR OLD.status NOT IN ('OPEN','ELIGIBILITY_CHECKED','OFFER_GENERATED','NEGOTIATING','OFFER_ACCEPTED')\n           OR NOT ((OLD.status <> 'OFFER_ACCEPTED' AND NEW.status IN ('CLOSED','EXPIRED'))\n                   OR (OLD.status='OPEN' AND NEW.status='ELIGIBILITY_CHECKED')\n                   OR (OLD.status='ELIGIBILITY_CHECKED' AND NEW.status='OFFER_GENERATED')\n                   OR (OLD.status='OFFER_GENERATED' AND NEW.status IN ('OFFER_GENERATED','NEGOTIATING'))\n                   OR (OLD.status='NEGOTIATING' AND NEW.status='NEGOTIATING')\n                   OR (OLD.status IN ('OFFER_GENERATED','NEGOTIATING') AND NEW.status='OFFER_ACCEPTED')\n                   OR (OLD.status='OFFER_ACCEPTED' AND NEW.status='AGREEMENT_CREATED')) THEN\n          RAISE EXCEPTION 'session transition forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n        END IF;\n      END IF;\n      RETURN NEW;\n    END $$;\n"
REVERSE = "\n    CREATE OR REPLACE FUNCTION neg_session_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $$\n    BEGIN\n      IF TG_OP = 'DELETE' THEN\n        RAISE EXCEPTION 'session deletion forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n      END IF;\n      IF ROW(NEW.tenant_id,NEW.customer_id,NEW.debt_id,NEW.contract_id,NEW.opened_at,NEW.expires_at,NEW.channel,NEW.actor_verification_id)\n         IS DISTINCT FROM ROW(OLD.tenant_id,OLD.customer_id,OLD.debt_id,OLD.contract_id,OLD.opened_at,OLD.expires_at,OLD.channel,OLD.actor_verification_id)\n         OR NEW.updated_at < OLD.updated_at OR NEW.event_seq < OLD.event_seq THEN\n        RAISE EXCEPTION 'session identity and clock invariant' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n      END IF;\n      IF NEW.status IS DISTINCT FROM OLD.status OR NEW.version IS DISTINCT FROM OLD.version THEN\n        IF NEW.version <> OLD.version + 1 OR OLD.status NOT IN ('OPEN','ELIGIBILITY_CHECKED','OFFER_GENERATED','NEGOTIATING')\n           OR NOT (NEW.status IN ('CLOSED','EXPIRED')\n                   OR (OLD.status='OPEN' AND NEW.status='ELIGIBILITY_CHECKED')\n                   OR (OLD.status='ELIGIBILITY_CHECKED' AND NEW.status='OFFER_GENERATED')\n                   OR (OLD.status='OFFER_GENERATED' AND NEW.status IN ('OFFER_GENERATED','NEGOTIATING'))\n                   OR (OLD.status='NEGOTIATING' AND NEW.status='NEGOTIATING')) THEN\n          RAISE EXCEPTION 'session transition forbidden' USING ERRCODE='23514', CONSTRAINT='neg_session_lifecycle';\n        END IF;\n      END IF;\n      RETURN NEW;\n    END $$;\n"


class Migration(migrations.Migration):
    dependencies = [("negotiation", "0016_remove_negotiationevent_neg_event_kind_and_more")]
    operations = [migrations.RunPython(forward, reverse)]
