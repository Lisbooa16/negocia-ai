from rest_framework import serializers


class ExchangeRequest(serializers.Serializer):
    token = serializers.RegexField(
        r"\Acg1_[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]\Z",
        max_length=47,
        trim_whitespace=False,
        write_only=True,
    )


class ExchangeResponse(serializers.Serializer):
    authenticated = serializers.BooleanField()
    expires_at = serializers.DateTimeField()


class ConsumerDebtResponse(serializers.Serializer):
    id = serializers.UUIDField()
    creditor_name = serializers.CharField()
    outstanding_amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    currency = serializers.CharField()
    due_date = serializers.DateField()
    balance_version = serializers.IntegerField()


class ConsumerDebtPageResponse(serializers.Serializer):
    results = ConsumerDebtResponse(many=True)
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()


class PaginationRequest(serializers.Serializer):
    offset = serializers.IntegerField(min_value=0, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=20)


class ConsumerErrorResponse(serializers.Serializer):
    code = serializers.CharField()
