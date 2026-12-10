from datetime import datetime

from rest_framework import serializers

from modules.audit.domain.enums import (
    AuditAction,
    AuditActorKind,
    AuditOutcome,
    AuditReason,
    AuditTargetType,
)
from modules.identity.interfaces.api.serializers import StrictSerializer


class AuditQuery(StrictSerializer):
    action = serializers.ChoiceField(choices=list(AuditAction), required=False)
    outcome = serializers.ChoiceField(choices=list(AuditOutcome), required=False)
    occurred_from = serializers.CharField(required=False)
    occurred_to = serializers.CharField(required=False)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=20)
    offset = serializers.IntegerField(min_value=0, default=0)

    def validate(self, attrs):
        for field in ("occurred_from", "occurred_to"):
            if field in attrs:
                try:
                    value = datetime.fromisoformat(attrs[field].replace("Z", "+00:00"))
                    if value.utcoffset() is None:
                        raise ValueError
                    attrs[field] = value
                except ValueError as exc:
                    raise serializers.ValidationError("Timezone-aware ISO 8601 required") from exc
        if (
            attrs.get("occurred_from")
            and attrs.get("occurred_to")
            and attrs["occurred_from"] > attrs["occurred_to"]
        ):
            raise serializers.ValidationError("Invalid interval")
        return attrs


class AuditResponse(serializers.Serializer):
    id = serializers.UUIDField()
    occurred_at = serializers.DateTimeField()
    actor_id = serializers.IntegerField(allow_null=True)
    actor_verified = serializers.BooleanField()
    actor_kind = serializers.ChoiceField(choices=list(AuditActorKind))
    consumer_actor_id = serializers.UUIDField(allow_null=True)
    consumer_session_id = serializers.UUIDField(allow_null=True)
    tenant_id = serializers.UUIDField()
    action = serializers.ChoiceField(choices=list(AuditAction))
    outcome = serializers.ChoiceField(choices=list(AuditOutcome))
    target_type = serializers.ChoiceField(choices=list(AuditTargetType), allow_null=True)
    target_id = serializers.UUIDField(allow_null=True)
    reason_code = serializers.ChoiceField(choices=list(AuditReason), allow_null=True)
    correlation_id = serializers.UUIDField()


class AuditPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    limit = serializers.IntegerField()
    offset = serializers.IntegerField()
    results = AuditResponse(many=True)
