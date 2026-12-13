from django.db import migrations

LINKS = (
    (
        "agreement",
        "agr_session_fk",
        "tenant_id,customer_id,debt_id,session_id",
        "negotiation_negotiationsession",
        "tenant_id,customer_id,debt_id,id",
    ),
    (
        "agreement",
        "agr_debt_fk",
        "tenant_id,contract_id,debt_id",
        "debts_debt",
        "tenant_id,contract_id,id",
    ),
    (
        "agreement",
        "agr_contract_fk",
        "tenant_id,customer_id,contract_id",
        "debts_contract",
        "tenant_id,customer_id,id",
    ),
    (
        "agreement",
        "agr_option_fk",
        "session_id,revision_id,option_id",
        "negotiation_offeroption",
        "session_id,revision_id,id",
    ),
    (
        "agreement",
        "agr_policy_fk",
        "tenant_id,policy_id,policy_version_id",
        "policy_negotiationpolicyversion",
        "tenant_id,policy_id,id",
    ),
    (
        "agreement",
        "agr_balance_fk",
        "debt_id,balance_version",
        "debts_debtbalanceversion",
        "debt_id,version",
    ),
    (
        "consent",
        "agr_consent_agreement_fk",
        "tenant_id,customer_id,debt_id,agreement_id",
        "agreements_agreement",
        "tenant_id,customer_id,debt_id,id",
    ),
    (
        "consent",
        "agr_consent_actor_fk",
        "tenant_id,customer_id,verification_id",
        "consumer_access_consumerverification",
        "tenant_id,customer_id,id",
    ),
    (
        "consent",
        "agr_consent_session_fk",
        "tenant_id,customer_id,consumer_session_id",
        "consumer_access_consumersession",
        "tenant_id,customer_id,id",
    ),
    (
        "consent",
        "agr_consent_option_fk",
        "session_id,revision_id,option_id",
        "negotiation_offeroption",
        "session_id,revision_id,id",
    ),
    (
        "installment",
        "agr_installment_fk",
        "tenant_id,agreement_id",
        "agreements_agreement",
        "tenant_id,id",
    ),
    (
        "agreementevent",
        "agr_event_fk",
        "tenant_id,agreement_id",
        "agreements_agreement",
        "tenant_id,id",
    ),
    (
        "agreementcommand",
        "agr_command_fk",
        "tenant_id,customer_id,debt_id,agreement_id",
        "agreements_agreement",
        "tenant_id,customer_id,debt_id,id",
    ),
    (
        "outboxevent",
        "agr_outbox_fk",
        "tenant_id,aggregate_id",
        "agreements_agreement",
        "tenant_id,id",
    ),
    (
        "transitioncommand",
        "agr_transition_fk",
        "tenant_id,agreement_id",
        "agreements_agreement",
        "tenant_id,id",
    ),
    ("transitioncommand", "agr_transition_event_fk", "event_id", "agreements_agreementevent", "id"),
)

IMMUTABLE = (
    "consent",
    "installment",
    "agreementevent",
    "agreementcommand",
    "outboxevent",
    "transitioncommand",
)

SQL = r"""
CREATE FUNCTION agr_projection_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'agreement deletion forbidden' USING ERRCODE='23514';
  END IF;
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'PENDING_PAYMENT' OR NEW.version <> 1 OR NEW.updated_at <> NEW.created_at THEN
      RAISE EXCEPTION 'agreement initial state' USING ERRCODE='23514';
    END IF;
  ELSE
    IF (to_jsonb(NEW) - ARRAY['status','version','updated_at']) IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['status','version','updated_at'])
       OR NEW.updated_at < OLD.updated_at OR NEW.version <> OLD.version + 1
       OR NOT ((OLD.status='PENDING_PAYMENT' AND NEW.status IN ('ACTIVE','OVERDUE','SETTLED','CANCELLED'))
           OR (OLD.status='ACTIVE' AND NEW.status IN ('OVERDUE','SETTLED','CANCELLED'))
           OR (OLD.status='OVERDUE' AND NEW.status IN ('ACTIVE','BREACHED','SETTLED','CANCELLED'))) THEN
      RAISE EXCEPTION 'agreement immutable terms or invalid transition' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER agr_projection_guard BEFORE INSERT OR UPDATE OR DELETE ON agreements_agreement
FOR EACH ROW EXECUTE FUNCTION agr_projection_guard();

CREATE FUNCTION agr_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE aid uuid; a agreements_agreement%ROWTYPE; c agreements_consent%ROWTYPE;
        expected_count integer; actual_count integer; total numeric;
BEGIN
  IF TG_TABLE_NAME='agreements_agreement' THEN aid := NEW.id;
  ELSIF TG_TABLE_NAME='agreements_outboxevent' THEN aid := NEW.aggregate_id;
  ELSIF TG_TABLE_NAME='negotiation_negotiationsession' THEN
    IF NEW.status NOT IN ('OFFER_ACCEPTED','AGREEMENT_CREATED') THEN RETURN NULL; END IF;
    SELECT id INTO aid FROM agreements_agreement WHERE session_id=NEW.id;
    IF aid IS NULL THEN RAISE EXCEPTION 'formalized session without agreement' USING ERRCODE='23514'; END IF;
  ELSE aid := NEW.agreement_id; END IF;
  SELECT * INTO STRICT a FROM agreements_agreement WHERE id=aid;
  SELECT * INTO c FROM agreements_consent WHERE id=a.consent_id AND agreement_id=a.id
    AND tenant_id=a.tenant_id AND customer_id=a.customer_id AND debt_id=a.debt_id;
  IF c.id IS NULL OR c.terms_hash<>a.terms_hash OR c.terms_schema_version<>a.terms_schema_version
     OR c.session_id<>a.session_id OR c.revision_id<>a.revision_id OR c.option_id<>a.option_id
     OR c.accepted_at<>a.created_at THEN
    RAISE EXCEPTION 'agreement consent mismatch' USING ERRCODE='23514';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM debts_debt d WHERE d.id=a.debt_id AND d.tenant_id=a.tenant_id
                  AND d.creditor_id=a.creditor_id AND d.contract_id=a.contract_id)
     OR NOT EXISTS (SELECT 1 FROM negotiation_offerrevision r WHERE r.id=a.revision_id
                  AND r.session_id=a.session_id AND r.policy_id=a.policy_id
                  AND r.policy_version_id=a.policy_version_id AND r.balance_version=a.balance_version)
     OR NOT EXISTS (SELECT 1 FROM negotiation_offeroption o WHERE o.id=a.option_id
                  AND o.exact_total=a.exact_total AND o.payable_total=a.payable_total
                  AND o.adjustment=a.conversion_adjustment)
     OR NOT EXISTS (SELECT 1 FROM consumer_access_consumersession cs WHERE cs.id=c.consumer_session_id
                  AND cs.verification_id=c.verification_id) THEN
    RAISE EXCEPTION 'agreement origin inconsistent' USING ERRCODE='23514';
  END IF;
  IF jsonb_typeof(c.terms->'payments') IS DISTINCT FROM 'array'
     OR (c.terms->>'schema_version')::integer <> a.terms_schema_version
     OR (c.terms->>'exact_total')::numeric <> a.exact_total
     OR (c.terms->>'payable_total')::numeric <> a.payable_total
     OR (c.terms->>'conversion_adjustment')::numeric <> a.conversion_adjustment THEN
    RAISE EXCEPTION 'agreement terms mismatch' USING ERRCODE='23514';
  END IF;
  expected_count := jsonb_array_length(c.terms->'payments');
  SELECT count(*),sum(amount) INTO actual_count,total FROM agreements_installment WHERE agreement_id=aid;
  IF expected_count < 1 OR expected_count > 25 OR actual_count <> expected_count OR total<>a.payable_total
     OR EXISTS (
       SELECT 1 FROM agreements_installment i LEFT JOIN LATERAL
       jsonb_array_elements(c.terms->'payments') WITH ORDINALITY AS p(item,n)
       ON n=i.sequence WHERE i.agreement_id=aid AND
       (item IS NULL OR (item->>'sequence')::integer IS DISTINCT FROM i.sequence
        OR item->>'kind' IS DISTINCT FROM i.payment_kind
        OR (item->>'index')::integer IS DISTINCT FROM i.installment_index
        OR (item->>'amount')::numeric IS DISTINCT FROM i.amount
        OR (item->>'due_date')::date IS DISTINCT FROM i.due_date)) THEN
    RAISE EXCEPTION 'agreement schedule incomplete' USING ERRCODE='23514';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM negotiation_negotiationsession s WHERE s.id=a.session_id
                 AND s.status='AGREEMENT_CREATED' AND s.current_revision_id=a.revision_id)
     OR NOT EXISTS (SELECT 1 FROM negotiation_negotiationevent e WHERE e.session_id=a.session_id
                     AND e.kind='OFFER_ACCEPTED' AND e.state_after='OFFER_ACCEPTED')
     OR NOT EXISTS (SELECT 1 FROM negotiation_negotiationevent e WHERE e.session_id=a.session_id
                     AND e.kind='AGREEMENT_CREATED' AND e.state_after='AGREEMENT_CREATED')
     OR NOT EXISTS (SELECT 1 FROM agreements_outboxevent o WHERE o.aggregate_id=aid
                     AND o.tenant_id=a.tenant_id AND o.occurred_at=a.created_at
                     AND o.payload=jsonb_build_object('schema_version',1,'agreement_id',a.id::text,
                         'debt_id',a.debt_id::text,'consent_id',a.consent_id::text))
     OR NOT EXISTS (SELECT 1 FROM agreements_agreementcommand cmd WHERE cmd.agreement_id=aid
                     AND cmd.operation='ACCEPT')
     OR NOT EXISTS (SELECT 1 FROM audit_auditevent e WHERE e.tenant_id=a.tenant_id AND e.target_id=aid
                     AND e.action='agreement.create' AND e.outcome='SUCCESS' AND e.actor_kind='CONSUMER'
                     AND e.consumer_actor_id=a.customer_id AND e.consumer_session_id=c.consumer_session_id)
     OR NOT EXISTS (SELECT 1 FROM audit_auditevent e WHERE e.tenant_id=a.tenant_id AND e.target_id=aid
                     AND e.action='agreement.accept' AND e.outcome='SUCCESS' AND e.actor_kind='CONSUMER') THEN
    RAISE EXCEPTION 'agreement formalization incomplete' USING ERRCODE='23514';
  END IF;
  IF (SELECT count(*) FROM agreements_agreementevent WHERE agreement_id=aid) <> a.version
     OR NOT EXISTS (SELECT 1 FROM agreements_agreementevent WHERE agreement_id=aid
                    AND sequence=a.version AND state_after=a.status AND occurred_at=a.updated_at)
     OR EXISTS (SELECT 1 FROM agreements_agreementevent WHERE agreement_id=aid AND sequence>1
                  AND evidence_reference IS NULL) THEN
    RAISE EXCEPTION 'agreement history inconsistent' USING ERRCODE='23514';
  END IF;
  IF EXISTS (
      SELECT 1 FROM (SELECT sequence,state_before,state_after,occurred_at,reason,
          lag(state_after) OVER (ORDER BY sequence) AS previous_state,
          lag(occurred_at) OVER (ORDER BY sequence) AS previous_time,
          row_number() OVER (ORDER BY sequence) AS expected_sequence
          FROM agreements_agreementevent WHERE agreement_id=aid) e
      WHERE sequence<>expected_sequence OR occurred_at<previous_time
         OR (sequence=1 AND (state_before IS NOT NULL OR state_after<>'PENDING_PAYMENT'
                             OR reason<>'AGREEMENT_CREATED'))
         OR (sequence>1 AND state_before IS DISTINCT FROM previous_state)) THEN
    RAISE EXCEPTION 'agreement history chain' USING ERRCODE='23514';
  END IF;
  IF a.version>1 AND (NOT EXISTS (SELECT 1 FROM audit_auditevent e WHERE e.tenant_id=a.tenant_id
                        AND e.target_id=aid AND e.action='agreement.transition' AND e.outcome='SUCCESS')
     OR NOT EXISTS (SELECT 1 FROM agreements_transitioncommand t
                     JOIN agreements_agreementevent e ON e.id=t.event_id
                     WHERE t.agreement_id=aid AND e.sequence=a.version
                     AND t.expected_version=a.version-1 AND t.target=a.status)) THEN
    RAISE EXCEPTION 'agreement transition incomplete' USING ERRCODE='23514';
  END IF;
  RETURN NULL;
END $$;
"""


def forward(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for table, name, columns, parent, targets in LINKS:
        editor.execute(
            f"ALTER TABLE agreements_{table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
            f"REFERENCES {parent} ({targets}) ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE"
        )
    for table in IMMUTABLE:
        editor.execute(
            f"CREATE TRIGGER agr_{table}_immutable BEFORE UPDATE OR DELETE ON agreements_{table} "
            "FOR EACH ROW EXECUTE FUNCTION neg_append_only()"
        )
    editor.execute(SQL, params=None)
    for table in (
        "agreements_agreement",
        *(f"agreements_{t}" for t in IMMUTABLE),
        "negotiation_negotiationsession",
    ):
        editor.execute(
            f"CREATE CONSTRAINT TRIGGER agr_complete AFTER INSERT OR UPDATE ON {table} "
            "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION agr_complete()"
        )


def reverse(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for table in (
        "agreements_agreement",
        *(f"agreements_{t}" for t in IMMUTABLE),
        "negotiation_negotiationsession",
    ):
        editor.execute(f"DROP TRIGGER agr_complete ON {table}")
    editor.execute(
        "DROP FUNCTION agr_complete(); DROP TRIGGER agr_projection_guard ON agreements_agreement; DROP FUNCTION agr_projection_guard()"
    )
    for table in IMMUTABLE:
        editor.execute(f"DROP TRIGGER agr_{table}_immutable ON agreements_{table}")
    for table, name, *_ in reversed(LINKS):
        editor.execute(f"ALTER TABLE agreements_{table} DROP CONSTRAINT {name}")


class Migration(migrations.Migration):
    dependencies = [
        ("agreements", "0001_initial"),
        ("negotiation", "0017_agreement_lifecycle"),
        ("audit", "0021_remove_auditevent_audit_valid_target_and_more"),
    ]
    operations = [migrations.RunPython(forward, reverse)]
