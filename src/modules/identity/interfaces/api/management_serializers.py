from rest_framework import serializers

from .serializers import StrictSerializer

ROLES = ["MANAGER", "OPERATOR"]
STATUSES = ["ACTIVE", "INACTIVE"]


class MembershipQuery(StrictSerializer):
    offset = serializers.IntegerField(default=0, min_value=0)
    limit = serializers.IntegerField(default=20, min_value=1, max_value=100)
    role = serializers.ChoiceField(choices=ROLES, required=False)
    status = serializers.ChoiceField(choices=STATUSES, required=False)


class MembershipPatch(StrictSerializer):
    role = serializers.ChoiceField(choices=ROLES, required=False)
    status = serializers.ChoiceField(choices=STATUSES, required=False)


class ManagedMembershipResponse(serializers.Serializer):
    id = serializers.UUIDField()
    username = serializers.CharField(source="user.username")
    role = serializers.ChoiceField(choices=ROLES)
    status = serializers.ChoiceField(choices=STATUSES)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class MembershipPageResponse(serializers.Serializer):
    count = serializers.IntegerField()
    offset = serializers.IntegerField()
    limit = serializers.IntegerField()
    results = ManagedMembershipResponse(many=True)


class InvitationRequest(StrictSerializer):
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=ROLES)


class ExistingInvitationAcceptance(StrictSerializer):
    token = serializers.CharField(
        min_length=43, max_length=128, trim_whitespace=False, write_only=True
    )


class NewInvitationAcceptance(ExistingInvitationAcceptance):
    username = serializers.CharField(max_length=150, trim_whitespace=False)
    password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)


class InvitationResult(serializers.Serializer):
    detail = serializers.CharField()
