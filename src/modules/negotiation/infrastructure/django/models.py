from typing import ClassVar
from uuid import uuid4

from django.db import models
from django.db.models import F, Q

from modules.negotiation.domain.session import OPERATING, EventType, SessionStatus


class NegotiationSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    contract_id = models.UUIDField()
    status = models.CharField(max_length=24)
    version = models.PositiveIntegerField(default=1)
    opened_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    channel = models.CharField(max_length=12, default="PORTAL")
    actor_verification_id = models.UUIDField()
    event_seq = models.PositiveIntegerField(default=0)
    current_revision_id = models.UUIDField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(
                    status__in=["OPEN", "ELIGIBILITY_CHECKED"], current_revision_id__isnull=True
                )
                | Q(
                    status__in=[
                        "OFFER_GENERATED",
                        "NEGOTIATING",
                        "OFFER_ACCEPTED",
                        "AGREEMENT_CREATED",
                    ],
                    current_revision_id__isnull=False,
                )
                | Q(status__in=["CLOSED", "EXPIRED"]),
                name="neg_session_offer_projection",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        *OPERATING,
                        "EXPIRED",
                        "CLOSED",
                        "OFFER_ACCEPTED",
                        "AGREEMENT_CREATED",
                    ]
                ),
                name="neg_session_runtime_status",
            ),
            models.UniqueConstraint(
                fields=["debt_id"], condition=Q(status__in=OPERATING), name="neg_one_operating_debt"
            ),
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "id"],
                name="neg_session_scope_unique",
            ),
            models.UniqueConstraint(fields=["tenant_id", "id"], name="neg_session_tenant_unique"),
            models.CheckConstraint(
                condition=Q(status__in=list(SessionStatus)), name="neg_session_status"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="neg_session_version"),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("opened_at"), updated_at__gte=F("opened_at")),
                name="neg_session_dates",
            ),
            models.CheckConstraint(condition=Q(channel="PORTAL"), name="neg_session_channel"),
        ]


class NegotiationEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    session_id = models.UUIDField()
    seq = models.PositiveIntegerField()
    occurred_at = models.DateTimeField()
    kind = models.CharField(max_length=32)
    channel = models.CharField(max_length=12, default="PORTAL")
    actor_kind = models.CharField(max_length=10, default="CONSUMER")
    actor_verification_id = models.UUIDField()
    correlation_id = models.UUIDField()
    state_before = models.CharField(max_length=24, null=True)
    state_after = models.CharField(max_length=24)
    revision_id = models.UUIDField(null=True)
    reason = models.CharField(max_length=40, null=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(reason__isnull=True)
                | Q(
                    reason__in=[
                        "ELIGIBLE",
                        "SESSION_EXPIRED",
                        "SESSION_TERMINAL",
                        "DEBT_NOT_OPEN",
                        "NON_POSITIVE_BALANCE",
                        "UNSUPPORTED_CURRENCY",
                        "INACTIVE_CHAIN",
                        "ACTIVE_AGREEMENT",
                        "FINANCIAL_SETTLEMENT_PENDING",
                        "NO_APPLICABLE_POLICY",
                        "POLICY_CONFLICT",
                        "AGREEMENT_CHECK_UNAVAILABLE",
                        "NO_FEASIBLE_OFFER",
                        "NO_FEASIBLE_COUNTEROFFER",
                        "CONSUMER_REQUEST",
                    ]
                ),
                name="neg_event_reason",
            ),
            models.UniqueConstraint(
                fields=["session_id", "revision_id"],
                condition=Q(kind="OFFER_EXPIRED"),
                name="neg_event_expiry_unique",
            ),
            models.UniqueConstraint(fields=["session_id", "seq"], name="neg_event_sequence_unique"),
            models.CheckConstraint(condition=Q(seq__gte=1), name="neg_event_sequence"),
            models.CheckConstraint(condition=Q(kind__in=list(EventType)), name="neg_event_kind"),
            models.CheckConstraint(
                condition=Q(channel="PORTAL", actor_kind="CONSUMER"), name="neg_event_origin"
            ),
            models.CheckConstraint(
                condition=Q(state_after__in=list(SessionStatus))
                & (Q(state_before__isnull=True) | Q(state_before__in=list(SessionStatus))),
                name="neg_event_states",
            ),
        ]


class NegotiationCommand(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    session_id = models.UUIDField()
    operation = models.CharField(max_length=24)
    key = models.UUIDField()
    intent = models.CharField(max_length=64)
    hmac_key_version = models.CharField(max_length=32, null=True)
    created_at = models.DateTimeField()
    revision_id = models.UUIDField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(hmac_key_version__isnull=True)
                | (Q(operation="COUNTER") & Q(hmac_key_version__regex=r"^[A-Za-z0-9_-]{1,32}$")),
                name="neg_command_hmac_version",
            ),
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "operation", "key"],
                name="neg_command_key_unique",
            ),
            models.CheckConstraint(
                condition=Q(
                    operation__in=["START", "CLOSE", "INITIAL", "COUNTER", "HANDOFF", "REFRESH"]
                ),
                name="neg_command_operation",
            ),
        ]


class EligibilityDecision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    session_id = models.UUIDField()
    reason = models.CharField(max_length=40)
    balance_version = models.PositiveBigIntegerField()
    policy_version_id = models.UUIDField(null=True)
    as_of = models.DateTimeField()
    business_date = models.DateField()
    actor_verification_id = models.UUIDField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(
                    reason__in=[
                        "ELIGIBLE",
                        "SESSION_EXPIRED",
                        "SESSION_TERMINAL",
                        "DEBT_NOT_OPEN",
                        "NON_POSITIVE_BALANCE",
                        "UNSUPPORTED_CURRENCY",
                        "INACTIVE_CHAIN",
                        "ACTIVE_AGREEMENT",
                        "FINANCIAL_SETTLEMENT_PENDING",
                        "NO_APPLICABLE_POLICY",
                        "POLICY_CONFLICT",
                        "AGREEMENT_CHECK_UNAVAILABLE",
                    ]
                ),
                name="neg_decision_reason",
            ),
            models.CheckConstraint(
                condition=Q(balance_version__gte=1), name="neg_decision_balance"
            ),
            models.CheckConstraint(
                condition=~Q(reason="ELIGIBLE") | Q(policy_version_id__isnull=False),
                name="neg_decision_selected",
            ),
        ]


class OfferRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    tenant_id = models.UUIDField()
    customer_id = models.UUIDField()
    debt_id = models.UUIDField()
    session_id = models.UUIDField()
    version = models.PositiveIntegerField()
    source = models.CharField(max_length=8)
    as_of = models.DateTimeField()
    expires_at = models.DateTimeField()
    business_date = models.DateField()
    policy_id = models.UUIDField()
    policy_version_id = models.UUIDField()
    balance_version = models.PositiveBigIntegerField()
    previous_revision_id = models.UUIDField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["session_id", "version"], name="neg_revision_number_unique"
            ),
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "session_id", "id"],
                name="neg_revision_scope_unique",
            ),
            models.UniqueConstraint(
                fields=["session_id", "id"], name="neg_revision_session_unique"
            ),
            models.CheckConstraint(
                condition=Q(source__in=["INITIAL", "COUNTER"]), name="neg_revision_source"
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1, balance_version__gte=1), name="neg_revision_versions"
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("as_of")), name="neg_revision_dates"
            ),
        ]


class OfferOption(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4)
    session_id = models.UUIDField()
    revision_id = models.UUIDField()
    mode = models.CharField(max_length=12)
    exact_total = models.DecimalField(max_digits=22, decimal_places=6)
    payable_total = models.DecimalField(max_digits=18, decimal_places=2)
    adjustment = models.DecimalField(max_digits=22, decimal_places=6)
    snapshot = models.JSONField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["revision_id", "mode"], name="neg_option_mode_unique"),
            models.UniqueConstraint(
                fields=["session_id", "revision_id", "id"], name="neg_option_scope_unique"
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["CASH", "INSTALLMENTS"]), name="neg_option_mode"
            ),
            models.CheckConstraint(
                condition=Q(exact_total__gt=0, payable_total__gt=0)
                & Q(payable_total=F("exact_total") + F("adjustment")),
                name="neg_option_amounts",
            ),
        ]
