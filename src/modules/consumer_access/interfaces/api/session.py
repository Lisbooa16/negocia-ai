from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from modules.audit.domain.enums import AuditActorKind
from modules.audit.infrastructure.service import record
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore

from .authentication import ConsumerPermission, ConsumerSessionAuthentication
from .views import ERRORS, HEADERS, ConsumerView


class ConsumerSessionResponse(serializers.Serializer):
    authenticated = serializers.BooleanField()
    identity_scope = serializers.UUIDField(
        help_text="Opaque cache boundary, never an authentication credential"
    )


class SessionView(ConsumerView):
    authentication_classes = (ConsumerSessionAuthentication,)
    permission_classes = (ConsumerPermission,)

    @extend_schema(responses={200: ConsumerSessionResponse, **ERRORS}, parameters=HEADERS[1:])
    def get(self, request):
        context = self.context(request)
        if request.query_params:
            from modules.consumer_access.domain.entities import ConsumerAccessError

            raise ConsumerAccessError("invalid_query", 400)
        with DjangoConsumerAccessStore().authenticated(context.credential) as authenticated:
            p = authenticated.principal
            record(
                "consumer.access.request",
                actor_kind=AuditActorKind.CONSUMER,
                consumer_actor_id=p.customer_id,
                consumer_session_id=p.session_id,
                tenant_id=p.tenant_id,
                mandatory=True,
            )
            result = {"authenticated": True, "identity_scope": str(p.session_id)}
        return Response(result)
