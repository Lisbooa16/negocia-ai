from typing import ClassVar
from uuid import uuid4

from django.db import models
from django.db.models import F, Q

from modules.payments.domain.contracts import ChargeStatus


class Scoped(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()

    class Meta:
        abstract = True


class FinancialAccount(Scoped):
    creditor_id = models.UUIDField()
    provider = models.CharField(max_length=80)
    account = models.CharField(max_length=160)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["provider", "account"], name="pay_receiver_identity"),
            models.UniqueConstraint(
                fields=["tenant_id", "creditor_id", "provider", "account"],
                name="pay_receiver_scope",
            ),
        ]


class FinancialConfiguration(Scoped):
    creditor_id = models.UUIDField()
    version = models.PositiveIntegerField()
    provider = models.CharField(max_length=80)
    account = models.CharField(max_length=160)
    capabilities = models.JSONField()
    operational = models.BooleanField(default=False)
    credential_reference = models.CharField(max_length=160)
    webhook_secret_reference = models.CharField(max_length=160)
    expiration_seconds = models.PositiveIntegerField()
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "creditor_id", "version"], name="pay_config_version"
            ),
            models.UniqueConstraint(
                fields=["provider", "account", "version"], name="pay_account_version"
            ),
            models.UniqueConstraint(
                fields=["tenant_id", "creditor_id", "id"], name="pay_config_scope"
            ),
            models.CheckConstraint(
                condition=Q(
                    version__gte=1, expiration_seconds__gte=60, expiration_seconds__lte=86400
                ),
                name="pay_config_values",
            ),
        ]


class PaymentCharge(Scoped):
    customer_id = models.UUIDField()
    creditor_id = models.UUIDField()
    debt_id = models.UUIDField()
    agreement_id = models.UUIDField()
    installment_id = models.UUIDField()
    configuration_id = models.UUIDField()
    provider = models.CharField(max_length=80)
    account = models.CharField(max_length=160)
    external_reference = models.CharField(max_length=160, unique=True)
    provider_key = models.CharField(max_length=160)
    external_id = models.CharField(max_length=160, null=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="BRL")
    status = models.CharField(max_length=12, default="CREATING")
    version = models.PositiveIntegerField(default=1)
    # Released only by a future approved authoritative closure protocol.
    blocking = models.BooleanField(default=True)
    pix = models.TextField(default="")
    qr = models.TextField(default="")
    expires_at = models.DateTimeField()
    confirmed_expires_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    attempt_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    next_attempt_at = models.DateTimeField()
    failure_code = models.CharField(max_length=32, default="")

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["next_attempt_at", "id"], name="pay_charge_work_idx"),
            models.Index(fields=["tenant_id", "agreement_id"], name="pay_charge_agreement_idx"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "installment_id"],
                condition=Q(blocking=True),
                name="pay_one_blocking_charge",
            ),
            models.UniqueConstraint(
                fields=["provider", "account", "provider_key"], name="pay_external_key"
            ),
            models.UniqueConstraint(
                fields=["provider", "account", "external_id"],
                condition=Q(external_id__isnull=False),
                name="pay_external_charge",
            ),
            models.UniqueConstraint(fields=["tenant_id", "id"], name="pay_charge_scope"),
            models.CheckConstraint(
                condition=Q(
                    status__in=list(ChargeStatus),
                    currency="BRL",
                    amount__gt=0,
                    amount__lte="9999999999999999.99",
                    version__gte=1,
                    attempts__lte=8,
                    blocking=True,
                    updated_at__gte=F("created_at"),
                    expires_at__gt=F("created_at"),
                ),
                name="pay_charge_values",
            ),
        ]


class PaymentQueryRecovery(Scoped):
    charge_id = models.UUIDField(unique=True)
    attempts = models.PositiveIntegerField(default=0)
    generation = models.PositiveIntegerField(default=1)
    attempt_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    next_attempt_at = models.DateTimeField()
    failure_code = models.CharField(max_length=32, default="")

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["next_attempt_at", "id"], name="pay_query_work_idx")
        ]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(attempts__lte=8, generation__gte=1), name="pay_query_budget"
            )
        ]


class PaymentQueryResume(Scoped):
    recovery_id = models.UUIDField()
    generation = models.PositiveIntegerField()
    authorization_reference = models.CharField(max_length=160)
    operator_reference = models.CharField(max_length=160)
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["recovery_id", "generation"], name="pay_query_resume_generation"
            )
        ]


class PaymentConsolidationWork(Scoped):
    agreement_id = models.UUIDField(unique=True)
    status = models.CharField(max_length=12, default="PENDING")
    requested_at = models.DateTimeField()
    next_attempt_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=64, default="")

    class Meta:
        indexes: ClassVar = [
            models.Index(
                fields=["status", "next_attempt_at", "id"], name="pay_consolidation_work_idx"
            )
        ]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=(
                    Q(status="PENDING", completed_at__isnull=True)
                    | Q(status="DONE", completed_at__isnull=False)
                ),
                name="pay_consolidation_state",
            )
        ]


class PaymentCommand(Scoped):
    customer_id = models.UUIDField()
    installment_id = models.UUIDField()
    charge_id = models.UUIDField()
    operation = models.CharField(max_length=12, default="CREATE")
    key = models.UUIDField()
    intent = models.CharField(max_length=64)
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "installment_id", "operation", "key"],
                name="pay_command_key",
            ),
            models.CheckConstraint(
                condition=Q(operation="CREATE", intent__regex=r"^[0-9a-f]{64}$"),
                name="pay_command_values",
            ),
        ]


class PaymentWebhookEvent(Scoped):
    configuration_id = models.UUIDField()
    provider = models.CharField(max_length=80)
    account = models.CharField(max_length=160)
    external_event_id = models.CharField(max_length=160)
    fingerprint = models.CharField(max_length=64)
    normalized = models.JSONField()
    received_at = models.DateTimeField()
    occurred_at = models.DateTimeField()
    correlation_id = models.UUIDField()
    status = models.CharField(max_length=12, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    failure_code = models.CharField(max_length=32, default="")
    processed_at = models.DateTimeField(null=True)

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["status", "next_attempt_at", "id"], name="pay_inbox_work_idx")
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["provider", "account", "external_event_id"], name="pay_inbox_identity"
            ),
            models.UniqueConstraint(fields=["tenant_id", "id"], name="pay_inbox_scope"),
            models.CheckConstraint(
                condition=Q(
                    status__in=["PENDING", "DONE", "BLOCKED"],
                    attempts__lte=8,
                    fingerprint__regex=r"^[0-9a-f]{64}$",
                )
                & (
                    Q(status="DONE", processed_at__isnull=False)
                    | Q(status__in=["PENDING", "BLOCKED"], processed_at__isnull=True)
                ),
                name="pay_inbox_values",
            ),
        ]


class PaymentTransaction(Scoped):
    provider = models.CharField(max_length=80)
    account = models.CharField(max_length=160)
    external_transaction_id = models.CharField(max_length=160)
    external_charge_id = models.CharField(max_length=160)
    external_reference = models.CharField(max_length=160)
    amount_cents = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    confirmed_at = models.DateTimeField()
    received_at = models.DateTimeField()
    source_event_id = models.UUIDField()
    evidence_reference = models.CharField(max_length=160)
    correlation_id = models.UUIDField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["provider", "account", "external_transaction_id"],
                name="pay_transaction_identity",
            ),
            models.UniqueConstraint(fields=["tenant_id", "id"], name="pay_transaction_scope"),
            models.CheckConstraint(
                condition=Q(
                    amount_cents__gt=0,
                    amount_cents__lte=999999999999999999,
                    currency__regex=r"^[A-Z]{3}$",
                ),
                name="pay_transaction_values",
            ),
        ]


class PaymentAllocation(Scoped):
    transaction_id = models.UUIDField(unique=True)
    installment_id = models.UUIDField(unique=True)
    agreement_id = models.UUIDField()
    charge_id = models.UUIDField()
    amount_cents = models.PositiveBigIntegerField()
    created_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant_id", "agreement_id"], name="pay_allocation_agreement_idx")
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant_id", "id"], name="pay_allocation_scope")
        ]


class PaymentReconciliation(Scoped):
    transaction_id = models.UUIDField(null=True)
    event_id = models.UUIDField()
    charge_id = models.UUIDField(null=True)
    status = models.CharField(max_length=12)
    reason = models.CharField(max_length=40)
    created_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant_id", "charge_id", "status"], name="pay_recon_charge_idx")
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["event_id", "transaction_id", "status"], name="pay_reconciliation_identity"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["MATCHED", "DIVERGENT", "PENDING"]),
                name="pay_reconciliation_status",
            ),
            models.CheckConstraint(
                condition=Q(status="MATCHED", reason="EXACT")
                | Q(status="PENDING", reason="UNKNOWN_CHARGE")
                | Q(
                    status="DIVERGENT",
                    reason__in=[
                        "PARTIAL_PAYMENT",
                        "OVERPAYMENT",
                        "CURRENCY_MISMATCH",
                        "ACCOUNT_MISMATCH",
                        "CHARGE_IDENTITY_MISMATCH",
                        "DUPLICATE_FINANCIAL_PAYMENT",
                        "TERMINAL_AGREEMENT",
                        "TENANT_SUSPENDED",
                        "UNRESOLVED_DIVERGENCE",
                        "REVERSED_PAYMENT",
                        "TRANSACTION_IDENTITY_CONFLICT",
                    ],
                ),
                name="pay_reconciliation_reason",
            ),
        ]


class InstallmentPaymentState(Scoped):
    installment_id = models.UUIDField(unique=True)
    agreement_id = models.UUIDField()
    due_date = models.DateField()
    status = models.CharField(max_length=8, default="PENDING")
    version = models.PositiveIntegerField(default=1)
    allocation_id = models.UUIDField(null=True, unique=True)
    paid_at = models.DateTimeField(null=True)
    rule_version = models.UUIDField(null=True)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["status", "due_date", "id"], name="pay_overdue_candidates"),
            models.Index(
                fields=["tenant_id", "agreement_id", "status"], name="pay_state_agreement_idx"
            ),
        ]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(version__gte=1)
                & (
                    Q(status="PAID", allocation_id__isnull=False, paid_at__isnull=False)
                    | Q(
                        status__in=["PENDING", "OVERDUE"],
                        allocation_id__isnull=True,
                        paid_at__isnull=True,
                    )
                )
                & (~Q(status="OVERDUE") | Q(rule_version__isnull=False)),
                name="pay_projection_values",
            ),
        ]


class PaymentEvent(Scoped):
    aggregate_id = models.UUIDField()
    event_type = models.CharField(max_length=40)
    reference_id = models.UUIDField()
    rule_version = models.UUIDField(null=True)
    occurred_at = models.DateTimeField()
    correlation_id = models.UUIDField()


class PaymentOutbox(Scoped):
    event_id = models.UUIDField(unique=True)
    aggregate_id = models.UUIDField()
    aggregate_version = models.PositiveIntegerField()
    event_type = models.CharField(max_length=40)
    schema_version = models.PositiveIntegerField(default=1)
    occurred_at = models.DateTimeField()
    correlation_id = models.UUIDField()
    payload = models.JSONField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(schema_version=1, aggregate_version__gte=1), name="pay_outbox_contract"
            )
        ]


class SettlementHold(Scoped):
    agreement_id = models.UUIDField(unique=True)
    debt_id = models.UUIDField()
    evidence_id = models.UUIDField()
    balance_version = models.PositiveBigIntegerField()
    created_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant_id", "debt_id"], name="pay_settlement_hold_idx")
        ]


class ApprovedTolerance(Scoped):
    agreement_id = models.UUIDField(unique=True)
    rule_id = models.UUIDField()
    rule_version = models.UUIDField()
    approved_by = models.CharField(max_length=160)
    effective_from = models.DateField()
    effective_until = models.DateField()
    grace_days = models.PositiveIntegerField()
    inclusive = models.BooleanField()
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(grace_days__lte=365, effective_until__gte=F("effective_from")),
                name="pay_tolerance_values",
            )
        ]


class OutboxDelivery(Scoped):
    origin = models.CharField(max_length=12)
    event_id = models.UUIDField()
    status = models.CharField(max_length=8, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    attempt_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    next_attempt_at = models.DateTimeField()
    delivered_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=32, default="")

    class Meta:
        indexes: ClassVar = [
            models.Index(
                fields=["origin", "status", "next_attempt_at", "id"], name="pay_delivery_work_idx"
            )
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["origin", "event_id"], name="pay_delivery_identity"),
            models.CheckConstraint(
                condition=Q(origin__in=["AGREEMENTS", "PAYMENTS"], attempts__lte=8)
                & (
                    Q(status="SENT", delivered_at__isnull=False)
                    | Q(status__in=["PENDING", "FAILED"], delivered_at__isnull=True)
                ),
                name="pay_delivery_values",
            ),
        ]


class OutboxReceipt(Scoped):
    origin = models.CharField(max_length=12)
    event_id = models.UUIDField()
    consumer = models.CharField(max_length=80)
    received_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["origin", "event_id", "consumer"], name="pay_consumer_receipt"
            )
        ]
