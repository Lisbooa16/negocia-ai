import re
from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from modules.debts.domain.exceptions import InvalidFinancialError
from modules.debts.domain.monetary_amount import monetary_amount


@extend_schema_field(
    {"type": "string", "pattern": r"^[0-9]{1,16}(\.[0-9]{1,2})?$", "example": "5000.00"}
)
class MonetaryField(serializers.Field):
    def __init__(self, *, positive=True, **kwargs):
        self.positive = positive
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", data):
            raise serializers.ValidationError("Decimal string required.")
        try:
            return monetary_amount(Decimal(data), positive=self.positive)
        except InvalidFinancialError:
            raise serializers.ValidationError("Invalid monetary amount.") from None

    def to_representation(self, value):
        return format(monetary_amount(value), ".2f")


class BusinessDateField(serializers.DateField):
    def __init__(self, **kwargs):
        super().__init__(input_formats=["%Y-%m-%d"], **kwargs)

    def to_internal_value(self, value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise serializers.ValidationError("ISO date required.")
        return super().to_internal_value(value)
