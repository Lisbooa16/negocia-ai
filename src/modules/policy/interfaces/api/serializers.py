import re
from datetime import UTC
from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from modules.debts.interfaces.api.serializers import StringField
from modules.identity.interfaces.api.serializers import StrictSerializer
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_terms import PolicyTerms, amount
from modules.policy.domain.policy_version import PolicyVersionStatus
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.shared.domain.currency import Currency


@extend_schema_field(
    {"type": "string", "pattern": r"^[0-9]{1,16}(\.[0-9]{1,2})?$", "example": "50.00"}
)
class AmountField(serializers.Field):
    def __init__(self, *, percentage=False, **kwargs):
        self.percentage = percentage
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", data):
            raise serializers.ValidationError("Decimal string required.")
        try:
            return amount(Decimal(data), percentage=self.percentage)
        except InvalidPolicyError:
            raise serializers.ValidationError("Invalid amount.") from None

    def to_representation(self, value):
        return format(value, ".2f")


@extend_schema_field(
    {
        "type": "string",
        "pattern": r"^[0-9]{1,2}(\.[0-9]{1,2})?$",
        "example": "10.00",
        "description": "Percentage 0..99.99, at most two decimal places; JSON string required.",
    }
)
class PercentageField(AmountField):
    def __init__(self, **kwargs):
        super().__init__(percentage=True, **kwargs)


class StrictIntegerField(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            raise serializers.ValidationError("JSON integer required.")
        return super().to_internal_value(data)


class AwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.search(r"(?:Z|[+-][0-9]{2}:[0-9]{2})$", data):
            raise serializers.ValidationError("Explicit timezone required.")
        return super().to_internal_value(data).astimezone(UTC)


class TermsSerializer(StrictSerializer):
    discount_min_pct = PercentageField()
    discount_initial_pct = PercentageField()
    discount_max_pct = PercentageField()
    max_installments = StrictIntegerField(min_value=1, max_value=24)
    min_installment_amount = AmountField()
    min_down_payment_pct = PercentageField()
    first_payment_max_days = StrictIntegerField(min_value=0, max_value=365)
    offer_expiry_hours = StrictIntegerField(min_value=1, max_value=168)
    currency = serializers.ChoiceField(choices=["BRL"])

    def validate(self, attrs):
        attrs["currency"] = Currency(attrs["currency"])
        PolicyTerms(**attrs)
        return attrs


class CriteriaSerializer(StrictSerializer):
    min_overdue_days = StrictIntegerField(
        min_value=0, max_value=2**31 - 1, required=False, allow_null=True
    )
    max_overdue_days = StrictIntegerField(
        min_value=0, max_value=2**31 - 1, required=False, allow_null=True
    )
    min_outstanding_amount = AmountField(required=False, allow_null=True)
    max_outstanding_amount = AmountField(required=False, allow_null=True)

    def validate(self, attrs):
        SelectionCriteria(**attrs)
        return attrs


class CreatePolicyRequest(StrictSerializer):
    creditor_id = serializers.UUIDField()
    portfolio_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    external_reference = StringField(max_length=100, trim_whitespace=False)
    name = StringField(max_length=255, trim_whitespace=False)
    terms = TermsSerializer()
    criteria = CriteriaSerializer()
    priority = StrictIntegerField(min_value=0, max_value=1000)
    effective_from = AwareDateTimeField(required=False, allow_null=True, default=None)
    effective_until = AwareDateTimeField(required=False, allow_null=True, default=None)


class VersionResponse(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.IntegerField()
    status = serializers.ChoiceField(choices=[value.value for value in PolicyVersionStatus])
    terms = TermsSerializer()
    criteria = CriteriaSerializer()
    priority = serializers.IntegerField(min_value=0, max_value=1000)
    effective_from = serializers.DateTimeField(allow_null=True)
    effective_until = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()
    published_at = serializers.DateTimeField(allow_null=True)


class PolicyResponse(serializers.Serializer):
    id = serializers.UUIDField(source="policy.id")
    creditor_id = serializers.UUIDField(source="policy.creditor_id")
    portfolio_id = serializers.UUIDField(source="policy.portfolio_id", allow_null=True)
    external_reference = serializers.CharField(source="policy.external_reference")
    name = serializers.CharField(source="policy.name")
    enabled = serializers.BooleanField(source="policy.enabled")
    created_at = serializers.DateTimeField(source="policy.created_at")
    updated_at = serializers.DateTimeField(source="policy.updated_at")
    latest_version = VersionResponse(
        help_text="Latest registered revision; DRAFT is never applicable to negotiation. enabled does not imply publication."
    )


class QueryIntegerField(serializers.IntegerField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"[0-9]+", data):
            raise serializers.ValidationError("Integer query parameter required.")
        return super().to_internal_value(data)


class QueryBooleanField(serializers.BooleanField):
    def to_internal_value(self, data):
        if data not in ("true", "false"):
            raise serializers.ValidationError("Use true or false.")
        return data == "true"


class PolicyQuery(StrictSerializer):
    creditor_id = serializers.UUIDField(required=False)
    portfolio_id = serializers.UUIDField(required=False)
    enabled = QueryBooleanField(required=False)
    offset = QueryIntegerField(min_value=0, max_value=2**31 - 1, default=0)
    limit = QueryIntegerField(min_value=1, max_value=100, default=20)

    def to_internal_value(self, data):
        if hasattr(data, "getlist") and any(len(data.getlist(key)) != 1 for key in data):
            raise serializers.ValidationError({"non_field_errors": ["Repeated query parameter."]})
        if hasattr(data, "dict"):
            data = data.dict()
        return super().to_internal_value(data)


class PolicyPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = PolicyResponse(many=True)


class CreateVersionRequest(StrictSerializer):
    expected_latest_version = StrictIntegerField(min_value=1, max_value=2**31 - 1)
    terms = TermsSerializer()
    criteria = CriteriaSerializer()
    priority = StrictIntegerField(min_value=0, max_value=1000)
    effective_from = AwareDateTimeField(required=False, allow_null=True, default=None)
    effective_until = AwareDateTimeField(required=False, allow_null=True, default=None)


class PublishVersionRequest(StrictSerializer):
    pass


class StrictBooleanField(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            raise serializers.ValidationError("JSON boolean required.")
        return data


class ChangeStatusRequest(StrictSerializer):
    enabled = StrictBooleanField()


class VersionQuery(StrictSerializer):
    offset = QueryIntegerField(min_value=0, max_value=2**31 - 1, default=0)
    limit = QueryIntegerField(min_value=1, max_value=100, default=20)
    status = serializers.ChoiceField(
        choices=[value.value for value in PolicyVersionStatus], required=False
    )

    def to_internal_value(self, data):
        if hasattr(data, "getlist") and any(len(data.getlist(key)) != 1 for key in data):
            raise serializers.ValidationError({"non_field_errors": ["Repeated query parameter."]})
        if hasattr(data, "dict"):
            data = data.dict()
        return super().to_internal_value(data)


class VersionPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = VersionResponse(many=True)


class PublicationResponse(serializers.Serializer):
    replayed = serializers.BooleanField()
    version = VersionResponse()
