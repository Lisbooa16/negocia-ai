from django.db import DatabaseError, connection, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.service import record
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import StrictSerializer

from .limits import consume
from .recovery import recovery


class RecoveryQuery(StrictSerializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    creditor_id = serializers.UUIDField(required=False)
    portfolio_id = serializers.UUIDField(required=False)

    def to_internal_value(self, data):
        if hasattr(data, "getlist") and any(len(data.getlist(key)) != 1 for key in data):
            raise serializers.ValidationError({"non_field_errors": ["Repeated filter"]})
        return super().to_internal_value(data)

    def validate(self, attrs):
        days = (attrs["date_to"] - attrs["date_from"]).days
        if not 0 <= days <= 365:
            raise serializers.ValidationError("Period must be between 1 and 366 days")
        return attrs


class RecoveryMetrics(serializers.Serializer):
    agreed_amount = serializers.CharField()
    gross_received_amount = serializers.CharField()
    gross_allocated_amount = serializers.CharField()
    agreements_created = serializers.IntegerField()
    current_settlement_holds = serializers.IntegerField()
    current_overdue_installments = serializers.IntegerField()
    agreements_settled_in_period = serializers.IntegerField()


class RecoveryPeriod(serializers.Serializer):
    timezone = serializers.CharField()

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.DateField()
        fields["to"] = serializers.DateField()
        return fields


class RecoveryDay(serializers.Serializer):
    date = serializers.DateField()
    agreed = serializers.CharField()
    received = serializers.CharField()
    allocated = serializers.CharField()


class RecoveryState(serializers.Serializer):
    status = serializers.CharField()
    count = serializers.IntegerField()


class RecoveryDivergence(serializers.Serializer):
    reason = serializers.CharField()
    decisions = serializers.IntegerField()
    affected_transactions = serializers.IntegerField()


class RecoveryCurrency(serializers.Serializer):
    currency = serializers.CharField()
    amount = serializers.CharField()


class PendingCorrelation(serializers.Serializer):
    decisions = serializers.IntegerField()
    affected_transactions = serializers.IntegerField()


class RecoveryResponse(serializers.Serializer):
    metrics_version = serializers.IntegerField()
    as_of = serializers.DateTimeField()
    period = RecoveryPeriod()
    currency = serializers.CharField()
    metrics = RecoveryMetrics()
    received_by_currency = RecoveryCurrency(many=True)
    current_agreement_states = RecoveryState(many=True)
    divergences = RecoveryDivergence(many=True)
    pending_correlation = PendingCorrelation(allow_null=True)
    series = RecoveryDay(many=True)
    availability = serializers.DictField(child=serializers.CharField())


class RecoveryView(APIView):
    @extend_schema(parameters=[RecoveryQuery], responses={200: RecoveryResponse})
    def get(self, request, tenant_id):
        # Authorization, all independent aggregates and mandatory audit share one snapshot.
        # No tenant writer lock is taken. PostgreSQL is required for this read model.
        if connection.vendor != "postgresql":
            return Response({"code": "reporting_unavailable"}, status=503)
        with authorized_operation(
            request.user.pk, tenant_id, "dashboard:read", write=False
        ) as preliminary:
            consume(request.user.pk, preliminary.tenant_id)
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("SET LOCAL statement_timeout = '5000ms'")
                cursor.execute("SELECT transaction_timestamp()")
                as_of = cursor.fetchone()[0]
            with authorized_operation(
                request.user.pk, tenant_id, "dashboard:read", write=False
            ) as context:
                request.authorized_tenant_context = context
                query = RecoveryQuery(data=request.query_params)
                query.is_valid(raise_exception=True)
                result = recovery(context, query.validated_data)
                result["as_of"] = as_of.isoformat()
                record(
                    "dashboard.recovery.read",
                    actor_id=request.user.pk,
                    tenant_id=context.tenant_id,
                    mandatory=True,
                )
        return Response(result)

    def handle_exception(self, exc):
        if isinstance(exc, (DatabaseError, AuditUnavailableError)):
            return Response({"code": "reporting_unavailable"}, status=503)
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        response["Vary"] = "Cookie"
        return response
