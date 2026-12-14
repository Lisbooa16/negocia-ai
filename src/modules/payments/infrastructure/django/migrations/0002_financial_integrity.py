"""Tenant links, append-only evidence and deferred cross-table financial checks."""

from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError

APPEND_ONLY = (
    "financialconfiguration",
    "paymentcommand",
    "paymenttransaction",
    "paymentallocation",
    "paymentreconciliation",
    "paymentevent",
    "paymentoutbox",
    "settlementhold",
    "approvedtolerance",
)
TABLES = (*APPEND_ONLY, "paymentcharge", "paymentwebhookevent", "installmentpaymentstate")

SQL = """
CREATE UNIQUE INDEX pay_installment_scope ON agreements_installment(tenant_id,agreement_id,id);
CREATE FUNCTION pay_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'payment evidence is append only' USING ERRCODE='23514'; END $$;

CREATE FUNCTION pay_charge_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'charge deletion forbidden' USING ERRCODE='23514'; END IF;
 IF (to_jsonb(NEW)-ARRAY['external_id','status','version','pix','qr','updated_at','attempts','attempt_id','lease_until','next_attempt_at','failure_code'])
 IS DISTINCT FROM
 (to_jsonb(OLD)-ARRAY['external_id','status','version','pix','qr','updated_at','attempts','attempt_id','lease_until','next_attempt_at','failure_code'])
 OR (OLD.external_id IS NOT NULL AND NEW.external_id IS DISTINCT FROM OLD.external_id)
 OR NEW.version NOT IN (OLD.version, OLD.version+1) OR NEW.updated_at<OLD.updated_at
 OR (OLD.status='CONFIRMED' AND NEW.status<>'CONFIRMED')
 OR (OLD.status IN ('EXPIRED','CANCELLED','FAILED') AND NEW.status NOT IN (OLD.status,'CONFIRMED'))
 OR (OLD.status='PENDING' AND NEW.status IN ('CREATING','FAILED'))
 THEN RAISE EXCEPTION 'invalid charge mutation' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_charge_guard BEFORE UPDATE OR DELETE ON payments_paymentcharge
FOR EACH ROW EXECUTE FUNCTION pay_charge_guard();

CREATE FUNCTION pay_inbox_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'inbox deletion forbidden' USING ERRCODE='23514'; END IF;
 IF (to_jsonb(NEW)-ARRAY['status','attempts','next_attempt_at','failure_code','processed_at'])
 IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','attempts','next_attempt_at','failure_code','processed_at'])
 OR (OLD.status='DONE' AND to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD))
 OR NEW.attempts<OLD.attempts
 THEN RAISE EXCEPTION 'invalid inbox mutation' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_inbox_guard BEFORE UPDATE OR DELETE ON payments_paymentwebhookevent
FOR EACH ROW EXECUTE FUNCTION pay_inbox_guard();

CREATE FUNCTION pay_state_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'projection deletion forbidden' USING ERRCODE='23514'; END IF;
 IF (to_jsonb(NEW)-ARRAY['status','version','allocation_id','paid_at','rule_version','updated_at'])
 IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','version','allocation_id','paid_at','rule_version','updated_at'])
 OR NEW.version<>OLD.version+1 OR NEW.updated_at<OLD.updated_at
 OR OLD.status='PAID' OR NEW.status NOT IN ('PAID','OVERDUE')
 OR (OLD.status='OVERDUE' AND NEW.status<>'PAID')
 THEN RAISE EXCEPTION 'invalid payment projection' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_state_guard BEFORE UPDATE OR DELETE ON payments_installmentpaymentstate
FOR EACH ROW EXECUTE FUNCTION pay_state_guard();

CREATE FUNCTION pay_charge_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM agreements_agreement a
 JOIN agreements_installment i ON i.agreement_id=a.id AND i.tenant_id=a.tenant_id
 JOIN payments_financialconfiguration c ON c.tenant_id=a.tenant_id AND c.creditor_id=a.creditor_id
 WHERE a.id=NEW.agreement_id AND a.tenant_id=NEW.tenant_id AND a.customer_id=NEW.customer_id
 AND a.creditor_id=NEW.creditor_id AND a.debt_id=NEW.debt_id AND i.id=NEW.installment_id
 AND i.amount=NEW.amount AND i.currency=NEW.currency AND c.id=NEW.configuration_id
 AND c.provider=NEW.provider AND c.account=NEW.account)
 THEN RAISE EXCEPTION 'charge scope mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_charge_scope BEFORE INSERT ON payments_paymentcharge
FOR EACH ROW EXECUTE FUNCTION pay_charge_scope();

CREATE FUNCTION pay_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM payments_paymenttransaction t
 JOIN payments_paymentcharge c ON c.tenant_id=t.tenant_id AND c.provider=t.provider
 AND c.account=t.account AND c.external_reference=t.external_reference
 JOIN agreements_installment i ON i.id=c.installment_id AND i.tenant_id=c.tenant_id
 JOIN agreements_agreement a ON a.id=i.agreement_id AND a.tenant_id=i.tenant_id
 WHERE t.id=NEW.transaction_id AND t.tenant_id=NEW.tenant_id AND c.id=NEW.charge_id
 AND i.id=NEW.installment_id AND a.id=NEW.agreement_id AND t.currency='BRL'
 AND (c.external_id IS NULL OR c.external_id=t.external_charge_id)
 AND t.amount_cents=NEW.amount_cents AND i.amount*100=NEW.amount_cents)
 THEN RAISE EXCEPTION 'invalid full allocation' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pay_allocation_guard BEFORE INSERT ON payments_paymentallocation
FOR EACH ROW EXECUTE FUNCTION pay_allocation_guard();

CREATE FUNCTION pay_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s payments_installmentpaymentstate; al payments_paymentallocation;
BEGIN
 IF TG_TABLE_NAME='payments_installmentpaymentstate' THEN
   SELECT * INTO s FROM payments_installmentpaymentstate WHERE id=NEW.id;
 ELSE
   SELECT * INTO s FROM payments_installmentpaymentstate WHERE installment_id=NEW.installment_id;
 END IF;
 IF s.status='PAID' THEN
   SELECT * INTO al FROM payments_paymentallocation WHERE id=s.allocation_id;
   IF al.id IS NULL OR al.installment_id<>s.installment_id OR al.tenant_id<>s.tenant_id
   OR al.agreement_id<>s.agreement_id OR NOT EXISTS(SELECT 1 FROM payments_paymenttransaction t
   WHERE t.id=al.transaction_id AND t.confirmed_at=s.paid_at)
   THEN RAISE EXCEPTION 'paid projection without allocation' USING ERRCODE='23514'; END IF;
 END IF;
 IF TG_TABLE_NAME='payments_paymentallocation' AND (s.id IS NULL OR s.status<>'PAID' OR s.allocation_id<>NEW.id)
 THEN RAISE EXCEPTION 'allocation without paid projection' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER pay_complete AFTER INSERT OR UPDATE ON payments_installmentpaymentstate
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_complete();
CREATE CONSTRAINT TRIGGER pay_complete AFTER INSERT ON payments_paymentallocation
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pay_complete();
"""


def forward(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(SQL)
    for table in TABLES:
        schema_editor.execute(
            f"ALTER TABLE payments_{table} ADD CONSTRAINT pay_{table}_tenant "
            "FOREIGN KEY (tenant_id) REFERENCES tenancy_tenant(id) ON DELETE RESTRICT"
        )
    for table in APPEND_ONLY:
        schema_editor.execute(
            f"CREATE TRIGGER pay_immutable BEFORE UPDATE OR DELETE ON payments_{table} "
            "FOR EACH ROW EXECUTE FUNCTION pay_immutable()"
        )
    links = [
        ("financialconfiguration", "tenant_id,creditor_id", "tenancy_creditor", "tenant_id,id"),
        (
            "paymentcharge",
            "tenant_id,creditor_id,configuration_id",
            "payments_financialconfiguration",
            "tenant_id,creditor_id,id",
        ),
        (
            "paymentcharge",
            "tenant_id,agreement_id,installment_id",
            "agreements_installment",
            "tenant_id,agreement_id,id",
        ),
        (
            "installmentpaymentstate",
            "tenant_id,agreement_id,installment_id",
            "agreements_installment",
            "tenant_id,agreement_id,id",
        ),
        (
            "paymentallocation",
            "tenant_id,transaction_id",
            "payments_paymenttransaction",
            "tenant_id,id",
        ),
        ("paymentallocation", "tenant_id,charge_id", "payments_paymentcharge", "tenant_id,id"),
        (
            "installmentpaymentstate",
            "tenant_id,allocation_id",
            "payments_paymentallocation",
            "tenant_id,id",
        ),
        (
            "paymenttransaction",
            "tenant_id,source_event_id",
            "payments_paymentwebhookevent",
            "tenant_id,id",
        ),
        ("paymentcommand", "tenant_id,charge_id", "payments_paymentcharge", "tenant_id,id"),
        (
            "paymentreconciliation",
            "tenant_id,event_id",
            "payments_paymentwebhookevent",
            "tenant_id,id",
        ),
        ("paymentreconciliation", "tenant_id,charge_id", "payments_paymentcharge", "tenant_id,id"),
        ("settlementhold", "tenant_id,agreement_id", "agreements_agreement", "tenant_id,id"),
        ("approvedtolerance", "tenant_id,agreement_id", "agreements_agreement", "tenant_id,id"),
    ]
    for index, (table, columns, target, targets) in enumerate(links):
        schema_editor.execute(
            f"ALTER TABLE payments_{table} ADD CONSTRAINT pay_link_{index} "
            f"FOREIGN KEY ({columns}) REFERENCES {target}({targets}) ON DELETE RESTRICT"
        )


def reverse(apps, schema_editor):
    if any(apps.get_model("payments", table).objects.exists() for table in TABLES):
        raise IrreversibleError("Payment records exist; preserve schema and evidence")
    if schema_editor.connection.vendor != "postgresql":
        return
    for index, table in enumerate(
        [
            "financialconfiguration",
            "paymentcharge",
            "paymentcharge",
            "installmentpaymentstate",
            "paymentallocation",
            "paymentallocation",
            "installmentpaymentstate",
            "paymenttransaction",
            "paymentcommand",
            "paymentreconciliation",
            "paymentreconciliation",
            "settlementhold",
            "approvedtolerance",
        ]
    ):
        schema_editor.execute(f"ALTER TABLE payments_{table} DROP CONSTRAINT pay_link_{index}")
    for table in TABLES:
        schema_editor.execute(f"ALTER TABLE payments_{table} DROP CONSTRAINT pay_{table}_tenant")
    for name in (
        "pay_immutable",
        "pay_charge_guard",
        "pay_inbox_guard",
        "pay_state_guard",
        "pay_charge_scope",
        "pay_allocation_guard",
        "pay_complete",
    ):
        schema_editor.execute(f"DROP FUNCTION {name}() CASCADE")
    schema_editor.execute("DROP INDEX pay_installment_scope")


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0001_initial"),
        ("agreements", "0005_agreementevent_rule_version_and_more"),
        ("audit", "0022_remove_auditevent_audit_valid_result_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
