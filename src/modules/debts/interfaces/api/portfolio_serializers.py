from rest_framework import serializers

from modules.debts.domain.portfolio import PortfolioStatus
from modules.identity.interfaces.api.serializers import StrictSerializer

from .serializers import PageQuery, StringField


class CreatePortfolioRequest(StrictSerializer):
    creditor_id = serializers.UUIDField()
    external_reference = StringField(max_length=100, trim_whitespace=False)
    name = StringField(max_length=255, trim_whitespace=False)


class UpdatePortfolioRequest(StrictSerializer):
    name = StringField(max_length=255, trim_whitespace=False, required=False)
    status = serializers.ChoiceField(
        choices=[value.value for value in PortfolioStatus], required=False
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one change required.")
        return attrs


class PortfolioResponse(serializers.Serializer):
    id = serializers.UUIDField()
    creditor_id = serializers.UUIDField()
    external_reference = serializers.CharField()
    name = serializers.CharField()
    status = serializers.ChoiceField(choices=[value.value for value in PortfolioStatus])
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class PortfolioQuery(PageQuery):
    creditor_id = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(
        choices=[value.value for value in PortfolioStatus], required=False
    )


class PortfolioPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = PortfolioResponse(many=True)
