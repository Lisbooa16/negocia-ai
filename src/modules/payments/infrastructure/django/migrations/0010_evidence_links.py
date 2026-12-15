from django.db import migrations

SQL = """
ALTER TABLE payments_paymentwebhookevent ADD CONSTRAINT pay_inbox_config_fk
FOREIGN KEY (configuration_id) REFERENCES payments_financialconfiguration(id) ON DELETE RESTRICT;
ALTER TABLE payments_paymentoutbox ADD CONSTRAINT pay_outbox_event_fk
FOREIGN KEY (event_id) REFERENCES payments_paymentevent(id) ON DELETE RESTRICT;

CREATE FUNCTION pay_inbox_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM payments_financialconfiguration c
 WHERE c.id=NEW.configuration_id AND c.tenant_id=NEW.tenant_id AND c.provider=NEW.provider
 AND c.account=NEW.account AND NEW.normalized->>'configuration_id'=c.id::text
 AND NEW.normalized->>'external_event_id'=NEW.external_event_id
 AND NEW.normalized->>'account'=c.account)
 THEN RAISE EXCEPTION 'inbox scope mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_inbox_scope BEFORE INSERT ON payments_paymentwebhookevent
FOR EACH ROW EXECUTE FUNCTION pay_inbox_scope();

CREATE FUNCTION pay_transaction_evidence() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM payments_paymentwebhookevent i
 WHERE i.id=NEW.source_event_id AND i.tenant_id=NEW.tenant_id
 AND i.provider=NEW.provider AND i.account=NEW.account
 AND i.normalized->>'kind'='CONFIRMED'
 AND i.normalized->>'external_transaction_id'=NEW.external_transaction_id
 AND i.normalized->>'external_charge_id'=NEW.external_charge_id
 AND i.normalized->>'external_reference'=NEW.external_reference
 AND i.normalized->>'currency'=NEW.currency
 AND (i.normalized->>'amount_cents')::numeric=NEW.amount_cents
 AND (i.normalized->>'occurred_at')::timestamptz=NEW.confirmed_at)
 THEN RAISE EXCEPTION 'financial fact without source evidence' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_transaction_evidence BEFORE INSERT ON payments_paymenttransaction
FOR EACH ROW EXECUTE FUNCTION pay_transaction_evidence();

CREATE FUNCTION pay_inbox_complete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status='DONE' AND NEW.normalized->>'kind'='CONFIRMED'
 AND NOT EXISTS(SELECT 1 FROM payments_paymentreconciliation r
 JOIN payments_paymenttransaction t ON t.id=r.transaction_id AND t.tenant_id=r.tenant_id
 WHERE r.event_id=NEW.id AND r.tenant_id=NEW.tenant_id AND r.status IN ('MATCHED','DIVERGENT'))
 THEN RAISE EXCEPTION 'inbox complete without reconciliation' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER pay_inbox_complete AFTER UPDATE ON payments_paymentwebhookevent
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_inbox_complete();
"""


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(SQL)


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
        ALTER TABLE payments_paymentwebhookevent DROP CONSTRAINT pay_inbox_config_fk;
        ALTER TABLE payments_paymentoutbox DROP CONSTRAINT pay_outbox_event_fk;
        DROP FUNCTION pay_inbox_scope() CASCADE;
        DROP FUNCTION pay_transaction_evidence() CASCADE;
        DROP FUNCTION pay_inbox_complete() CASCADE;
        """)


class Migration(migrations.Migration):
    dependencies = [("payments", "0009_paymentoutbox_pay_outbox_contract_and_more")]
    operations = [migrations.RunPython(forward, reverse)]
