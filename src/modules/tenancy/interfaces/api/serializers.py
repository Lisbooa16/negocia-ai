from rest_framework import serializers

from modules.identity.interfaces.api.serializers import StrictSerializer


class CreateCreditorRequest(StrictSerializer):
    external_reference = serializers.CharField(max_length=100)
    legal_name = serializers.CharField(max_length=255)
    display_name = serializers.CharField(
        max_length=255, allow_blank=True, required=False, default=""
    )


class UpdateCreditorRequest(StrictSerializer):
    legal_name = serializers.CharField(max_length=255, required=False)
    display_name = serializers.CharField(max_length=255, allow_blank=True, required=False)
    status = serializers.ChoiceField(choices=["ACTIVE", "INACTIVE"], required=False)


class CreditorResponse(serializers.Serializer):
    id = serializers.UUIDField()
    external_reference = serializers.CharField()
    legal_name = serializers.CharField()
    display_name = serializers.CharField()
    status = serializers.ChoiceField(choices=["ACTIVE", "INACTIVE"])
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class PageQuery(StrictSerializer):
    status = serializers.ChoiceField(choices=["ACTIVE", "INACTIVE"], required=False)
    offset = serializers.IntegerField(min_value=0, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=20)


class CreditorPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = CreditorResponse(many=True)
