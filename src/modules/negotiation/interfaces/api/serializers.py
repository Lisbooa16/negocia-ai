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


class InitialRequest(CloseRequest):
    first_payment_date = serializers.DateField(required=False)


class DecimalStringField(serializers.RegexField):
    def to_internal_value(self, data):
        if type(data) is not str:
            raise serializers.ValidationError("Decimal string required")
        return super().to_internal_value(data)


class UUIDStringField(serializers.UUIDField):
    def to_internal_value(self, data):
        if type(data) is not str:
            raise serializers.ValidationError("UUID string required")
        return super().to_internal_value(data)


class CounterRequest(InitialRequest):
    expected_offer_revision = UUIDStringField()
    monthly_budget = DecimalStringField(
        r"\A(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,2})?\Z", max_length=19, trim_whitespace=False
    )
    down_payment_budget = DecimalStringField(
        r"\A(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,2})?\Z", max_length=19, trim_whitespace=False
    )


class RefreshRequest(InitialRequest):
    expected_offer_revision = UUIDStringField()


class HandoffResponse(serializers.Serializer):
    requested = serializers.BooleanField()
    replayed = serializers.BooleanField()


class PaymentResponse(serializers.Serializer):
    kind = serializers.CharField()
    index = serializers.IntegerField(allow_null=True)
    amount = serializers.CharField()
    due_date = serializers.DateField()


class OptionResponse(serializers.Serializer):
    id = serializers.UUIDField()
    mode = serializers.CharField()
    discount_pct = serializers.CharField()
    exact_total = serializers.CharField()
    payable_total = serializers.CharField()
    rounding_adjustment = serializers.CharField()
    down_payment = serializers.CharField()
    payments = PaymentResponse(many=True)


class OfferResponse(serializers.Serializer):
    id = serializers.UUIDField(required=False)
    version = serializers.IntegerField(required=False)
    session_version = serializers.IntegerField(required=False)

    def get_fields(self):
        fields = super().get_fields()
        fields["source"] = serializers.CharField(required=False)
        return fields

    as_of = serializers.DateTimeField(required=False)
    expires_at = serializers.DateTimeField(required=False)
    status = serializers.CharField(required=False)
    replayed = serializers.BooleanField()
    options = OptionResponse(many=True, required=False)
    reason = serializers.CharField(required=False)
