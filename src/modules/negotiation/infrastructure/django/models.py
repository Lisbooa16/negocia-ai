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

    class Meta:
        constraints: ClassVar = [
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

    class Meta:
        constraints: ClassVar = [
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
    created_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "customer_id", "debt_id", "operation", "key"],
                name="neg_command_key_unique",
            ),
            models.CheckConstraint(
                condition=Q(operation__in=["START", "CLOSE"]), name="neg_command_operation"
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
