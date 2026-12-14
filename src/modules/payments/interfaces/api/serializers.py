from rest_framework import serializers


class ChargeResponse(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField()
    amount = serializers.CharField()
    currency = serializers.CharField()
    expires_at = serializers.DateTimeField()
    pix_copy_paste = serializers.CharField(allow_blank=True)
    qr_code = serializers.CharField(allow_blank=True)
    replayed = serializers.BooleanField(required=False)


class PaymentStatusResponse(serializers.Serializer):
    agreement_id = serializers.UUIDField()
    status = serializers.CharField()
    installments = serializers.ListField(child=serializers.DictField())
