from rest_framework import serializers

from modules.debts.domain.balance_update import MAX_VERSION
from modules.debts.domain.balance_version import BalanceReason, BalanceSource
from modules.identity.interfaces.api.serializers import StrictSerializer

from .financial_fields import MonetaryField
from .serializers import PageQuery, StringField


class ExpectedVersionField(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            raise serializers.ValidationError("Integer required.")
        return super().to_internal_value(data)


class BalanceUpdateRequest(StrictSerializer):
    expected_version = ExpectedVersionField(min_value=1, max_value=MAX_VERSION)
    external_update_reference = StringField(max_length=100, trim_whitespace=False)
    status = serializers.ChoiceField(choices=["OPEN", "SETTLED", "CANCELLED"])
    outstanding_amount = MonetaryField(positive=False, required=False)
    source = serializers.ChoiceField(choices=[BalanceSource.MANUAL, BalanceSource.EXTERNAL])  # type: ignore[assignment]
    reason_code = serializers.ChoiceField(choices=list(BalanceReason))

    def validate(self, attrs):
        present = "outstanding_amount" in attrs
        if (attrs["status"] == "CANCELLED" and present) or (
            attrs["status"] != "CANCELLED" and not present
        ):
            raise serializers.ValidationError("Invalid balance presence.")
        return attrs


class BalanceSnapshotResponse(serializers.Serializer):
    id = serializers.UUIDField()
    debt_id = serializers.UUIDField()
    version = serializers.IntegerField()
    previous_outstanding_amount = MonetaryField(positive=False, allow_null=True)
    outstanding_amount = MonetaryField(positive=False)
    previous_status = serializers.CharField(allow_null=True)
    status = serializers.CharField()
    currency = serializers.CharField()
    source = serializers.CharField()  # type: ignore[assignment]
    reason_code = serializers.CharField(allow_null=True)
    external_update_reference = serializers.CharField(allow_null=True)
    occurred_at = serializers.DateTimeField()


class BalanceUpdateResponse(serializers.Serializer):
    replayed = serializers.BooleanField()
    snapshot = BalanceSnapshotResponse()


class BalanceVersionQuery(PageQuery):
    pass


class BalanceVersionPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = BalanceSnapshotResponse(many=True)
