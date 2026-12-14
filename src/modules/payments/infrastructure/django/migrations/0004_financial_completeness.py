from django.db import migrations

SQL = """
ALTER TABLE payments_paymentreconciliation ADD CONSTRAINT pay_reconciliation_fact_fk
FOREIGN KEY (tenant_id,transaction_id) REFERENCES payments_paymenttransaction(tenant_id,id) ON DELETE RESTRICT;

CREATE FUNCTION pay_fact_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid; kind text; action_name text;
BEGIN
 IF TG_TABLE_NAME='payments_paymenttransaction' THEN
   target=NEW.id; kind='PaymentConfirmed'; action_name='payment.transaction.confirm';
 ELSIF TG_TABLE_NAME='payments_paymentallocation' THEN
   target=NEW.id; kind='InstallmentPaid'; action_name='payment.allocation.create';
 ELSIF TG_TABLE_NAME='payments_paymentcharge' THEN
   target=NEW.id; kind='ChargeReserved'; action_name='payment.charge.reserve';
 ELSE RETURN NULL;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM audit_auditevent a WHERE a.tenant_id=NEW.tenant_id
 AND a.action=action_name AND a.outcome='SUCCESS' AND a.target_id=target)
 OR NOT EXISTS(SELECT 1 FROM payments_paymentevent e JOIN payments_paymentoutbox o
 ON o.event_id=e.id AND o.tenant_id=e.tenant_id AND o.event_type=e.event_type
 WHERE e.tenant_id=NEW.tenant_id AND e.reference_id=target AND e.event_type=kind)
 THEN RAISE EXCEPTION 'incomplete payment audit/outbox' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER pay_fact_complete AFTER INSERT ON payments_paymenttransaction
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_fact_complete();
CREATE CONSTRAINT TRIGGER pay_fact_complete AFTER INSERT ON payments_paymentallocation
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_fact_complete();
CREATE CONSTRAINT TRIGGER pay_fact_complete AFTER INSERT ON payments_paymentcharge
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_fact_complete();

CREATE FUNCTION pay_hold_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM agreements_agreement a JOIN payments_paymentallocation al
 ON al.agreement_id=a.id AND al.tenant_id=a.tenant_id
 WHERE a.id=NEW.agreement_id AND a.tenant_id=NEW.tenant_id AND a.debt_id=NEW.debt_id
 AND a.status='SETTLED' AND al.id=NEW.evidence_id AND a.balance_version=NEW.balance_version)
 THEN RAISE EXCEPTION 'settlement hold without evidence' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_hold_guard BEFORE INSERT ON payments_settlementhold
FOR EACH ROW EXECUTE FUNCTION pay_hold_guard();

CREATE FUNCTION pay_state_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM agreements_installment i WHERE i.tenant_id=NEW.tenant_id
 AND i.id=NEW.installment_id AND i.agreement_id=NEW.agreement_id AND i.due_date=NEW.due_date)
 THEN RAISE EXCEPTION 'payment projection scope mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.status='OVERDUE' AND NOT EXISTS(SELECT 1 FROM payments_approvedtolerance r
 WHERE r.tenant_id=NEW.tenant_id AND r.agreement_id=NEW.agreement_id AND r.rule_version=NEW.rule_version)
 THEN RAISE EXCEPTION 'overdue without approved binding' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_state_scope BEFORE INSERT OR UPDATE ON payments_installmentpaymentstate
FOR EACH ROW EXECUTE FUNCTION pay_state_scope();
"""


def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(SQL)


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "ALTER TABLE payments_paymentreconciliation DROP CONSTRAINT pay_reconciliation_fact_fk"
        )
        for name in ("pay_fact_complete", "pay_hold_guard", "pay_state_scope"):
            schema_editor.execute(f"DROP FUNCTION {name}() CASCADE")


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0003_alter_paymentreconciliation_transaction_id"),
        ("audit", "0023_remove_auditevent_audit_valid_target_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
