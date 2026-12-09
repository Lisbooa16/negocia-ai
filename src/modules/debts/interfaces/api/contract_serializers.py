from rest_framework import serializers

from modules.identity.interfaces.api.serializers import StrictSerializer

from .serializers import PageQuery, StringField


class CreateContractRequest(StrictSerializer):
    creditor_id = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    external_reference = StringField(max_length=100, trim_whitespace=False)


class ContractResponse(serializers.Serializer):
    id = serializers.UUIDField()
    creditor_id = serializers.UUIDField()
    external_reference = serializers.CharField()
    customer_id = serializers.UUIDField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class ContractQuery(PageQuery):
    creditor_id = serializers.UUIDField(required=False)
    customer_id = serializers.UUIDField(required=False)


class ContractPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = ContractResponse(many=True)
