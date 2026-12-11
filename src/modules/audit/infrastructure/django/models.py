from typing import ClassVar

from django.db import models
from django.db.models import Q

from modules.audit.domain.enums import (
    AuditAction,
    AuditActorKind,
    AuditOutcome,
    AuditReason,
    AuditTargetType,
    valid_result,
)


def choices(enum):
    return [(value.value, value.name) for value in enum]


def result_constraint():
    result = Q(pk__isnull=True)
    for action in AuditAction:
        for outcome in AuditOutcome:
            for reason in [None, *AuditReason]:
                if valid_result(action, outcome, reason):
                    result |= Q(
                        action=action.value,
                        outcome=outcome.value,
                        reason_code=reason.value if reason else None,
                    )
    return result


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    occurred_at = models.DateTimeField()
    actor_kind = models.CharField(
        max_length=10, choices=choices(AuditActorKind), default="ANONYMOUS"
    )
    consumer_actor_id = models.UUIDField(null=True)
    consumer_session_id = models.UUIDField(null=True)
    actor_id = models.PositiveBigIntegerField(null=True)
    actor_ref = models.CharField(max_length=100, null=True)
    actor_verified = models.BooleanField()
    tenant_id = models.UUIDField(null=True)
    action = models.CharField(max_length=40, choices=choices(AuditAction))
    outcome = models.CharField(max_length=10, choices=choices(AuditOutcome))
    target_type = models.CharField(max_length=24, null=True, choices=choices(AuditTargetType))
    target_id = models.UUIDField(null=True)
    reason_code = models.CharField(max_length=45, null=True, choices=choices(AuditReason))
    correlation_id = models.UUIDField(db_index=True)
    metadata = models.JSONField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant_id", "-occurred_at", "-id"], name="audit_tenant_time_idx"),
            models.Index(fields=["action", "-occurred_at"], name="audit_action_time_idx"),
        ]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=~Q(action="policy.resolve")
                | (
                    Q(
                        outcome__in=["SUCCESS", "DENIED"],
                        actor_kind="STAFF",
                        actor_verified=True,
                        actor_id__isnull=False,
                        tenant_id__isnull=False,
                        target_id__isnull=False,
                    )
                    & (
                        Q(outcome="SUCCESS", target_type="POLICY_VERSION")
                        | Q(outcome="DENIED", target_type="DEBT")
                    )
                )
                | Q(
                    action="policy.resolve",
                    outcome="FAILURE",
                    target_id__isnull=True,
                    target_type__isnull=True,
                ),
                name="audit_policy_resolution_identity",
            ),
            models.CheckConstraint(
                condition=Q(outcome="SUCCESS", reason_code__isnull=True)
                | (~Q(outcome="SUCCESS") & Q(reason_code__isnull=False)),
                name="audit_reason_presence",
            ),
            models.CheckConstraint(condition=result_constraint(), name="audit_valid_result"),
            models.CheckConstraint(
                condition=(
                    Q(
                        actor_kind="STAFF",
                        actor_id__isnull=False,
                        actor_id__gt=0,
                        actor_verified=True,
                        actor_ref__isnull=True,
                        consumer_actor_id__isnull=True,
                        consumer_session_id__isnull=True,
                    )
                    | Q(
                        actor_kind="CONSUMER",
                        actor_id__isnull=True,
                        actor_ref__isnull=True,
                        actor_verified=True,
                        tenant_id__isnull=False,
                        consumer_actor_id__isnull=False,
                        consumer_session_id__isnull=False,
                    )
                    | (
                        Q(actor_kind="DECLARED", actor_ref__isnull=False)
                        | Q(actor_kind__in=["ANONYMOUS", "SYSTEM"], actor_ref__isnull=True)
                    )
                    & Q(
                        actor_id__isnull=True,
                        actor_verified=False,
                        consumer_actor_id__isnull=True,
                        consumer_session_id__isnull=True,
                    )
                ),
                name="audit_valid_actor",
            ),
            models.CheckConstraint(
                condition=Q(target_id__isnull=True, target_type__isnull=True)
                | Q(
                    target_id__isnull=False,
                    target_type__isnull=False,
                    target_type__in=[value.value for value in AuditTargetType],
                ),
                name="audit_valid_target",
            ),
            models.CheckConstraint(
                condition=~Q(action__in=["auth.login", "auth.logout"])
                | Q(tenant_id__isnull=True, target_id__isnull=True),
                name="audit_global_auth",
            ),
        ]
