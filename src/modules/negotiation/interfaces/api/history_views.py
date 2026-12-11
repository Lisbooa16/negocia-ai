from django.db import DatabaseError
from django.utils.cache import patch_vary_headers
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.security.rate_limiter import RedisConsumerRateLimiter
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.negotiation.application.history import (
    GetNegotiationHistory,
    GetStaffNegotiationHistory,
)
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.history import DjangoHistoryRepository

from .views import NegotiationView


class HistoryQuery(serializers.Serializer):
    after = serializers.IntegerField(min_value=0, max_value=2147483647, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=20)


class HistoryEventResponse(serializers.Serializer):
    id = serializers.UUIDField()
    seq = serializers.IntegerField()
    occurred_at = serializers.DateTimeField()
    kind = serializers.CharField()
    channel = serializers.CharField()
    state_before = serializers.CharField(allow_null=True)
    state_after = serializers.CharField()
    revision_id = serializers.UUIDField(allow_null=True)
    reason = serializers.CharField(allow_null=True)


class StaffHistoryEventResponse(HistoryEventResponse):
    actor_kind = serializers.CharField()
    correlation_id = serializers.UUIDField()


class HistoryResponse(serializers.Serializer):
    results = HistoryEventResponse(many=True)
    next_after = serializers.IntegerField(allow_null=True)


class StaffHistoryResponse(HistoryResponse):
    results = StaffHistoryEventResponse(many=True)


def query(request):
    if set(request.query_params) - {"after", "limit"} or any(
        len(request.query_params.getlist(k)) != 1 for k in request.query_params
    ):
        raise NegotiationError("invalid_query", 400)
    serializer = HistoryQuery(data=request.query_params)
    if not serializer.is_valid():
        raise NegotiationError("invalid_pagination", 400)
    return serializer.validated_data


class ConsumerHistoryView(NegotiationView):
    audit_action = "negotiation.history.read"

    @extend_schema(
        responses={200: HistoryResponse, **ERRORS}, parameters=[HistoryQuery, *HEADERS[1:]]
    )
    def get(self, request, session_id):
        context = self.context(request)
        result = GetNegotiationHistory(DjangoHistoryRepository()).execute(
            context, session_id, **query(request)
        )
        return Response(HistoryResponse(result).data)


class StaffHistoryView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        patch_vary_headers(response, ("Cookie",))
        return response

    def handle_exception(self, exc):
        if isinstance(exc, (DatabaseError, AuditUnavailableError)):
            exc = NegotiationError("negotiation_state_unavailable", 503)
        if isinstance(exc, (NegotiationError, ConsumerAccessError)):
            response = Response({"code": exc.code}, status=exc.status)
            if isinstance(exc, ConsumerAccessError) and exc.retry:
                response["Retry-After"] = str(exc.retry)
            return response
        return super().handle_exception(exc)

    @extend_schema(
        responses={200: StaffHistoryResponse, **ERRORS}, parameters=[HistoryQuery, *HEADERS[1:]]
    )
    def get(self, request, tenant_id, session_id):
        with authorized_operation(
            request.user.pk, str(tenant_id), "negotiation:history:read", write=False
        ) as context:
            request.authorized_tenant_context = context
        # Quota network call precedes all write locks. Repository reauthorizes
        # Membership under Tenant-first locks before reading any business data.
        RedisConsumerRateLimiter().consume(
            f"negotiation-staff:{context.actor_id}:{context.tenant_id}",
            request.META.get("REMOTE_ADDR", "unknown"),
            reading=True,
        )
        result = GetStaffNegotiationHistory(DjangoHistoryRepository()).execute(
            context, session_id, **query(request)
        )
        return Response(StaffHistoryResponse(result).data)
