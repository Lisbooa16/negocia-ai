from rest_framework import serializers

from modules.identity.interfaces.api.serializers import StrictSerializer

from .financial_fields import BusinessDateField, MonetaryField
from .serializers import PageQuery, StringField


class CreateDebtRequest(StrictSerializer):
    contract_id = serializers.UUIDField()
    portfolio_id = serializers.UUIDField()
    external_reference = StringField(max_length=100, trim_whitespace=False)
    original_amount = MonetaryField()
    outstanding_amount = MonetaryField()
    currency = serializers.ChoiceField(choices=["BRL"])
    due_date = BusinessDateField()


class DebtResponse(serializers.Serializer):
    id = serializers.UUIDField()
    creditor_id = serializers.UUIDField()
    external_reference = serializers.CharField()
    contract_id = serializers.UUIDField()
    portfolio_id = serializers.UUIDField()
    original_amount = MonetaryField()
    outstanding_amount = MonetaryField()
    currency = serializers.ChoiceField(choices=["BRL"])
    due_date = serializers.DateField()
    status = serializers.ChoiceField(choices=["OPEN", "SETTLED", "CANCELLED"])
    balance_version = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class DebtQuery(PageQuery):
    creditor_id = serializers.UUIDField(required=False)
    customer_id = serializers.UUIDField(required=False)
    contract_id = serializers.UUIDField(required=False)
    portfolio_id = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=["OPEN", "SETTLED", "CANCELLED"], required=False)
    due_date_from = BusinessDateField(required=False)
    due_date_to = BusinessDateField(required=False)

    def validate(self, attrs):
        if (
            attrs.get("due_date_from")
            and attrs.get("due_date_to")
            and attrs["due_date_from"] > attrs["due_date_to"]
        ):
            raise serializers.ValidationError("Invalid date interval.")
        return attrs


class DebtPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = DebtResponse(many=True)
