from rest_framework import serializers

from modules.identity.interfaces.api.serializers import StrictSerializer


class StringField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("String required.")
        return super().to_internal_value(data)


class CreateCustomerRequest(StrictSerializer):
    full_name = StringField(max_length=255, trim_whitespace=False)
    cpf = StringField(max_length=14, trim_whitespace=False, write_only=True)


class UpdateCustomerRequest(StrictSerializer):
    full_name = StringField(max_length=255, trim_whitespace=False)


class CustomerResponse(serializers.Serializer):
    id = serializers.UUIDField()
    full_name = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class PageQuery(StrictSerializer):
    offset = serializers.IntegerField(min_value=0, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=20)


class CustomerPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = CustomerResponse(many=True)
