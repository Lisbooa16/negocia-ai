from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers


@extend_schema_field(OpenApiTypes.BINARY)
class CSVFileField(serializers.FileField):
    pass


class ImportRequest(serializers.Serializer):
    file = CSVFileField()


class ImportErrorDetailResponse(serializers.Serializer):
    line = serializers.IntegerField()
    field = serializers.CharField()
    code = serializers.CharField()


class ImportErrorResponse(serializers.Serializer):
    code = serializers.CharField()
    detail = serializers.CharField()
    errors = ImportErrorDetailResponse(many=True, required=False)  # type: ignore[assignment]
    truncated = serializers.BooleanField(required=False)


class ImportBatchResponse(serializers.Serializer):
    id = serializers.UUIDField()
    portfolio_id = serializers.UUIDField()
    schema_version = serializers.CharField()
    status = serializers.CharField()
    total_rows = serializers.IntegerField()
    customers_created = serializers.IntegerField()
    customers_reused = serializers.IntegerField()
    contracts_created = serializers.IntegerField()
    contracts_reused = serializers.IntegerField()
    debts_created = serializers.IntegerField()
    debts_skipped = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    completed_at = serializers.DateTimeField()


class ImportResponse(serializers.Serializer):
    replayed = serializers.BooleanField()
    batch = ImportBatchResponse()
