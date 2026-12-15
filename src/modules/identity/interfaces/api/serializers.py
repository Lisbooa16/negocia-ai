from drf_spectacular.utils import OpenApiParameter
from rest_framework import serializers


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError(
                {"non_field_errors": ["Unknown or forbidden fields."]}
            )
        return super().to_internal_value(data)


class LoginRequest(StrictSerializer):
    username = serializers.CharField(max_length=150, trim_whitespace=False)
    password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)


class LoginResponse(serializers.Serializer):
    username = serializers.CharField()
    authenticated = serializers.BooleanField()


class CsrfResponse(serializers.Serializer):
    csrf_token = serializers.CharField()


class MembershipResponse(serializers.Serializer):
    tenant_id = serializers.UUIDField()
    tenant_name = serializers.CharField()
    role = serializers.ChoiceField(choices=["MANAGER", "OPERATOR"])


class MeResponse(serializers.Serializer):
    username = serializers.CharField()
    memberships = MembershipResponse(many=True)


class ContextMembershipResponse(MembershipResponse):
    permissions = serializers.ListField(child=serializers.CharField())


class ContextResponse(serializers.Serializer):
    username = serializers.CharField()
    memberships = ContextMembershipResponse(many=True)


class ErrorResponse(serializers.Serializer):
    code = serializers.CharField()
    detail = serializers.CharField()


ERROR_RESPONSES = {code: ErrorResponse for code in (400, 403, 404, 409, 429, 503)}
AUTH_ERROR_RESPONSES = {code: ERROR_RESPONSES[code] for code in (400, 403, 429, 503)}
BUSINESS_ERROR_RESPONSES = {code: ERROR_RESPONSES[code] for code in (400, 403, 404, 409, 503)}
CSRF_HEADER = OpenApiParameter(
    # Match drf-spectacular's automatic header to avoid duplicate HTTP headers.
    "X-CSRFTOKEN",
    str,
    OpenApiParameter.HEADER,
    required=True,
    description="Masked token from GET /api/v1/auth/csrf/; include the matching CSRF cookie. Refresh after login.",
)
