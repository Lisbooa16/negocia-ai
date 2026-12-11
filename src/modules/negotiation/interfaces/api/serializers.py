from rest_framework import serializers


class SessionResponse(serializers.Serializer):
    id = serializers.UUIDField()
    debt_id = serializers.UUIDField()
    status = serializers.CharField()
    version = serializers.IntegerField()
    opened_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()
    expired = serializers.BooleanField()
    replayed = serializers.BooleanField()


class CloseRequest(serializers.Serializer):
    expected_session_version = serializers.IntegerField(min_value=1)


class EligibilityResponse(serializers.Serializer):
    id = serializers.UUIDField()
    session_id = serializers.UUIDField()
    reason = serializers.CharField()
    as_of = serializers.DateTimeField()
    business_date = serializers.DateField()
