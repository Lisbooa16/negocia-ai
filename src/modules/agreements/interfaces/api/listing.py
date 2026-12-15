from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from modules.agreements.infrastructure.listing import DjangoAgreementReader
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.interfaces.api.views import ERRORS, HEADERS
from modules.identity.interfaces.api.serializers import StrictSerializer
from modules.negotiation.interfaces.api.views import NegotiationView
from modules.policy.interfaces.api.serializers import QueryIntegerField


class AgreementQuery(StrictSerializer):
    offset = QueryIntegerField(min_value=0, max_value=2147483647, default=0)
    limit = QueryIntegerField(min_value=1, max_value=100, default=20)
    session_id = serializers.UUIDField(required=False)

    def to_internal_value(self, data):
        if hasattr(data, "getlist") and any(len(data.getlist(key)) != 1 for key in data):
            raise serializers.ValidationError({"non_field_errors": ["Repeated parameter"]})
        return super().to_internal_value(data)


class AgreementSummary(serializers.Serializer):
    id = serializers.UUIDField()
    session_id = serializers.UUIDField()
    status = serializers.CharField()
    payable_total = serializers.CharField()
    created_at = serializers.DateTimeField()


class AgreementPage(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = AgreementSummary(many=True)


class AgreementListView(NegotiationView):
    audit_action = "agreement.read"

    @extend_schema(
        operation_id="consumer_agreements_list",
        parameters=[AgreementQuery, *HEADERS[1:]],
        responses={200: AgreementPage, **ERRORS},
    )
    def get(self, request):
        context = self.context(request)
        query = AgreementQuery(data=request.query_params)
        if not query.is_valid():
            raise ConsumerAccessError("invalid_query", 400)
        return Response(
            AgreementPage(DjangoAgreementReader().page(context, **query.validated_data)).data
        )
