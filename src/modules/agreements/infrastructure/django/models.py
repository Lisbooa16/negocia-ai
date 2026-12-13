from typing import ClassVar
from uuid import uuid4

from django.db import models
from django.db.models import F, Q

from modules.agreements.domain.lifecycle import BLOCKING, AgreementStatus, TransitionReason


class Agreement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    creditor_id = models.UUIDField()
    debt_id = models.UUIDField()
    contract_id = models.UUIDField()
    session_id = models.UUIDField(unique=True)
    revision_id = models.UUIDField()
    option_id = models.UUIDField(unique=True)
    consent_id = models.UUIDField(unique=True)
    policy_id = models.UUIDField()
    policy_version_id = models.UUIDField()
    balance_version = models.PositiveBigIntegerField()
    status = models.CharField(max_length=24, default="PENDING_PAYMENT")
    version = models.PositiveIntegerField(default=1)
    exact_total = models.DecimalField(max_digits=22, decimal_places=6)
    payable_total = models.DecimalField(max_digits=18, decimal_places=2)
    conversion_adjustment = models.DecimalField(max_digits=22, decimal_places=6)
    terms_hash = models.CharField(max_length=64)
    terms_schema_version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant_id", "debt_id", "status"], name="agr_debt_status_idx"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "debt_id"],
                condition=Q(status__in=BLOCKING),
                name="agr_one_blocking_debt",
            ),
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "id"], name="agr_scope_unique"
            ),
            models.UniqueConstraint(fields=["tenant_id", "id"], name="agr_tenant_unique"),
            models.CheckConstraint(
                condition=Q(status__in=list(AgreementStatus)), name="agr_status"
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1, balance_version__gte=1, terms_schema_version=1),
                name="agr_versions",
            ),
            models.CheckConstraint(
                condition=Q(
                    exact_total__gt=0,
                    payable_total__gt=0,
                    exact_total__lte="9999999999999999.99",
                    payable_total__lte="9999999999999999.99",
                    conversion_adjustment__gte="-0.005",
                    conversion_adjustment__lte="0.005",
                )
                & Q(payable_total=F("exact_total") + F("conversion_adjustment")),
                name="agr_financial_identity",
            ),
            models.CheckConstraint(condition=Q(updated_at__gte=F("created_at")), name="agr_clock"),
            models.CheckConstraint(
                condition=Q(terms_hash__regex=r"^[0-9a-f]{64}$"), name="agr_hash"
            ),
        ]


class Consent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    agreement_id = models.UUIDField(unique=True)
    session_id = models.UUIDField()
    revision_id = models.UUIDField()
    option_id = models.UUIDField()
    verification_id = models.UUIDField()
    consumer_session_id = models.UUIDField()
    channel = models.CharField(max_length=12, default="PORTAL")
    accepted_at = models.DateTimeField()
    terms_schema_version = models.PositiveIntegerField(default=1)
    terms_hash = models.CharField(max_length=64)
    terms = models.JSONField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "agreement_id", "id"], name="agr_consent_scope"
            ),
            models.CheckConstraint(
                condition=Q(channel="PORTAL", terms_schema_version=1), name="agr_consent_contract"
            ),
            models.CheckConstraint(
                condition=Q(terms_hash__regex=r"^[0-9a-f]{64}$"), name="agr_consent_hash"
            ),
        ]


class Installment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    agreement_id = models.UUIDField()
    sequence = models.PositiveIntegerField()
    payment_kind = models.CharField(max_length=12)
    installment_index = models.PositiveIntegerField(null=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="BRL")
    due_date = models.DateField()
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["agreement_id", "sequence"], name="agr_payment_sequence"
            ),
            models.CheckConstraint(
                condition=Q(
                    sequence__gte=1,
                    sequence__lte=25,
                    amount__gt=0,
                    amount__lte="9999999999999999.99",
                    currency="BRL",
                ),
                name="agr_payment_values",
            ),
            models.CheckConstraint(
                condition=Q(
                    payment_kind="INSTALLMENT",
                    installment_index__gte=1,
                    installment_index__lte=24,
                    installment_index__isnull=False,
                )
                | Q(payment_kind__in=["CASH", "DOWN_PAYMENT"], installment_index__isnull=True),
                name="agr_payment_kind",
            ),
        ]


class AgreementEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    agreement_id = models.UUIDField()
    sequence = models.PositiveIntegerField()
    state_before = models.CharField(max_length=24, null=True)
    state_after = models.CharField(max_length=24)
    reason = models.CharField(max_length=32)
    actor_reference = models.UUIDField()
    evidence_reference = models.UUIDField(null=True)
    rule_version = models.UUIDField(null=True)
    correlation_id = models.UUIDField()
    occurred_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(state_after__in=["BREACHED", "CANCELLED"])
                | Q(rule_version__isnull=False),
                name="agr_event_rule_version",
            ),
            models.CheckConstraint(
                condition=Q(
                    sequence=1,
                    state_before__isnull=True,
                    state_after="PENDING_PAYMENT",
                    reason="AGREEMENT_CREATED",
                    evidence_reference__isnull=True,
                )
                | (
                    Q(sequence__gte=2, state_before__isnull=False, evidence_reference__isnull=False)
                    & (
                        Q(
                            state_before="PENDING_PAYMENT",
                            state_after="ACTIVE",
                            reason="PAYMENT_CONFIRMED",
                        )
                        | Q(
                            state_before="OVERDUE",
                            state_after="ACTIVE",
                            reason="REGULARIZATION_CONFIRMED",
                        )
                        | Q(
                            state_before__in=["PENDING_PAYMENT", "ACTIVE"],
                            state_after="OVERDUE",
                            reason="OBLIGATION_OVERDUE",
                        )
                        | Q(
                            state_before__in=["PENDING_PAYMENT", "ACTIVE", "OVERDUE"],
                            state_after="SETTLED",
                            reason="FULL_SETTLEMENT_CONFIRMED",
                        )
                        | Q(
                            state_before="OVERDUE", state_after="BREACHED", reason="BREACH_APPROVED"
                        )
                        | Q(
                            state_before__in=["PENDING_PAYMENT", "ACTIVE", "OVERDUE"],
                            state_after="CANCELLED",
                            reason="CANCELLATION_APPROVED",
                        )
                    )
                ),
                name="agr_event_transition",
            ),
            models.UniqueConstraint(fields=["agreement_id", "sequence"], name="agr_event_sequence"),
            models.CheckConstraint(
                condition=Q(sequence__gte=1, state_after__in=list(AgreementStatus))
                & (Q(state_before__isnull=True) | Q(state_before__in=list(AgreementStatus))),
                name="agr_event_states",
            ),
            models.CheckConstraint(
                condition=Q(reason__in=["AGREEMENT_CREATED", *TransitionReason]),
                name="agr_event_reason",
            ),
        ]


class AgreementCommand(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    agreement_id = models.UUIDField()
    operation = models.CharField(max_length=12, default="ACCEPT")
    key = models.UUIDField()
    intent = models.CharField(max_length=64)
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "operation", "key"],
                name="agr_command_key",
            ),
            models.CheckConstraint(
                condition=Q(operation="ACCEPT", intent__regex=r"^[0-9a-f]{64}$"),
                name="agr_command_contract",
            ),
        ]


class OutboxEvent(models.Model):
    """Durable envelope only. NEG-8 owns delivery and consumer deduplication."""

    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    aggregate_id = models.UUIDField(unique=True)
    aggregate_version = models.PositiveIntegerField(default=1)
    event_type = models.CharField(max_length=32, default="AgreementCreated")
    schema_version = models.PositiveIntegerField(default=1)
    occurred_at = models.DateTimeField()
    correlation_id = models.UUIDField()
    payload = models.JSONField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(aggregate_version=1, schema_version=1, event_type="AgreementCreated"),
                name="agr_outbox_contract",
            ),
        ]


class TransitionCommand(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    agreement_id = models.UUIDField()
    key = models.UUIDField()
    expected_version = models.PositiveIntegerField()
    target = models.CharField(max_length=24)
    event_id = models.UUIDField(unique=True)
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "agreement_id", "key"], name="agr_transition_key"
            ),
            models.CheckConstraint(
                condition=Q(expected_version__gte=1, target__in=list(AgreementStatus)),
                name="agr_transition_contract",
            ),
        ]
