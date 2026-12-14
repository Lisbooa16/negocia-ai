from rest_framework import serializers


class AcceptRequest(serializers.Serializer):
    expected_session_version = serializers.IntegerField(min_value=1)
    offer_revision_id = serializers.UUIDField()
    offer_option_id = serializers.UUIDField()
    terms_schema_version = serializers.IntegerField(min_value=1, max_value=1)
    terms_hash = serializers.RegexField(r"^[0-9a-f]{64}$")
    accepted = serializers.BooleanField()


class AcceptedPaymentResponse(serializers.Serializer):
    sequence = serializers.IntegerField()
    kind = serializers.ChoiceField(choices=["CASH", "DOWN_PAYMENT", "INSTALLMENT"])
    index = serializers.IntegerField(allow_null=True)
    amount = serializers.CharField()
    due_date = serializers.DateField()


class TermsResponse(serializers.Serializer):
    tenant_id = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    creditor_id = serializers.UUIDField()
    creditor_name = serializers.CharField()
    debt_id = serializers.UUIDField()
    debt_reference = serializers.CharField()
    session_id = serializers.UUIDField()
    session_version = serializers.IntegerField()
    revision_id = serializers.UUIDField()
    option_id = serializers.UUIDField()
    policy_id = serializers.UUIDField()
    policy_version_id = serializers.UUIDField()
    balance_version = serializers.IntegerField()
    original_amount = serializers.CharField()
    discount_base = serializers.CharField()
    discount_pct = serializers.CharField()
    discount_amount = serializers.CharField()
    exact_total = serializers.CharField()
    payable_total = serializers.CharField()
    conversion_adjustment = serializers.CharField()
    mode = serializers.ChoiceField(choices=["CASH", "INSTALLMENTS"])
    down_payment = serializers.CharField()
    payments = AcceptedPaymentResponse(many=True)
    expires_at = serializers.DateTimeField()
    consent_text = serializers.CharField()
    schema_version = serializers.IntegerField()


class PresentationResponse(serializers.Serializer):
    terms = TermsResponse()
    terms_hash = serializers.CharField()


class ReceiptResponse(serializers.Serializer):
    schema_version = serializers.IntegerField()
    agreement_id = serializers.UUIDField()
    accepted_at = serializers.DateTimeField()
    terms_hash = serializers.CharField()
    terms = TermsResponse()


class AgreementResponse(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField()
    version = serializers.IntegerField()
    receipt = ReceiptResponse()
    replayed = serializers.BooleanField(required=False)
