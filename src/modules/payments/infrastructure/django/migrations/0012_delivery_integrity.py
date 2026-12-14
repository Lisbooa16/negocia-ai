from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError

SQL = """
CREATE TRIGGER pay_immutable BEFORE UPDATE OR DELETE ON payments_outboxreceipt
FOR EACH ROW EXECUTE FUNCTION pay_immutable();
CREATE FUNCTION pay_delivery_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.origin='AGREEMENTS' AND EXISTS(SELECT 1 FROM agreements_outboxevent e
 WHERE e.id=NEW.event_id AND e.tenant_id=NEW.tenant_id) THEN RETURN NEW;
 ELSIF NEW.origin='PAYMENTS' AND EXISTS(SELECT 1 FROM payments_paymentoutbox e
 WHERE e.id=NEW.event_id AND e.tenant_id=NEW.tenant_id) THEN RETURN NEW;
 END IF;
 RAISE EXCEPTION 'outbox delivery scope mismatch' USING ERRCODE='23514';
END $$;
CREATE TRIGGER pay_delivery_scope BEFORE INSERT ON payments_outboxdelivery
FOR EACH ROW EXECUTE FUNCTION pay_delivery_scope();
CREATE TRIGGER pay_receipt_scope BEFORE INSERT ON payments_outboxreceipt
FOR EACH ROW EXECUTE FUNCTION pay_delivery_scope();

CREATE FUNCTION pay_delivery_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'delivery deletion forbidden' USING ERRCODE='23514'; END IF;
 IF (NEW.id,NEW.tenant_id,NEW.origin,NEW.event_id) IS DISTINCT FROM (OLD.id,OLD.tenant_id,OLD.origin,OLD.event_id)
 OR NEW.attempts<OLD.attempts OR OLD.status='SENT' AND to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD)
 THEN RAISE EXCEPTION 'invalid outbox delivery mutation' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_delivery_guard BEFORE UPDATE OR DELETE ON payments_outboxdelivery
FOR EACH ROW EXECUTE FUNCTION pay_delivery_guard();
"""


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(SQL)


def reverse(apps, schema_editor):
    if (
        apps.get_model("payments", "OutboxReceipt").objects.exists()
        or apps.get_model("payments", "OutboxDelivery").objects.exists()
    ):
        raise IrreversibleError("Outbox evidence exists; preserve delivery state")
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
        DROP TRIGGER pay_immutable ON payments_outboxreceipt;
        DROP FUNCTION pay_delivery_scope() CASCADE;
        DROP FUNCTION pay_delivery_guard() CASCADE;
        """)


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0011_outboxdelivery_outboxreceipt"),
        ("audit", "0024_remove_auditevent_audit_valid_result_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
