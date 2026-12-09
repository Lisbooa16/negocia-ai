from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    PolymorphicProxySerializer,
    extend_schema,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.identity.application.use_cases.accept_invitation import AcceptInvitation
from modules.identity.application.use_cases.create_invitation import CreateInvitation
from modules.identity.application.use_cases.update_membership import UpdateMembership
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.identity.infrastructure.repositories.invitations import DjangoInvitations, token_digest
from modules.identity.infrastructure.repositories.membership_management import (
    DjangoMembershipManagement,
)
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.infrastructure.security.invitation_rate_limiter import (
    RedisInvitationRateLimiter,
)

from .management_serializers import (
    ExistingInvitationAcceptance,
    InvitationRequest,
    InvitationResult,
    ManagedMembershipResponse,
    MembershipPageResponse,
    MembershipPatch,
    MembershipQuery,
    NewInvitationAcceptance,
)
from .serializers import CSRF_HEADER, ERROR_RESPONSES

CORRELATION = OpenApiParameter("X-Correlation-ID", str, OpenApiParameter.HEADER, response=True)

RETRY = OpenApiParameter("Retry-After", int, OpenApiParameter.HEADER, response=[429])


@method_decorator(never_cache, name="dispatch")
class MembershipListView(APIView):
    @extend_schema(
        operation_id="memberships_list",
        parameters=[MembershipQuery, CORRELATION],
        responses={200: MembershipPageResponse, **ERROR_RESPONSES},
        description="Manager session; membership:list. Database pagination, maximum 100.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, str(tenant_id), "membership:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = MembershipQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            params = query.validated_data
            rows, count = DjangoMembershipManagement().page(context, **params)
            return Response(
                MembershipPageResponse(
                    {
                        "count": count,
                        "offset": params["offset"],
                        "limit": params["limit"],
                        "results": rows,
                    }
                ).data
            )


@method_decorator(never_cache, name="dispatch")
class MembershipDetailView(APIView):
    @extend_schema(
        responses={200: ManagedMembershipResponse, **ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Manager session; membership:list. External resources return 404.",
    )
    def get(self, request, tenant_id, membership_id):
        with authorized_operation(
            request.user.pk, str(tenant_id), "membership:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            return Response(
                ManagedMembershipResponse(
                    DjangoMembershipManagement().get(context, membership_id)
                ).data
            )

    @extend_schema(
        request=MembershipPatch,
        parameters=[CSRF_HEADER, CORRELATION],
        responses={200: ManagedMembershipResponse, **ERROR_RESPONSES},
        description="Manager session, CSRF, membership:manage. Last eligible manager: 409. No-op preserves timestamps.",
    )
    def patch(self, request, tenant_id, membership_id):
        request.audit_action = "membership.change_status"
        with authorized_operation(
            request.user.pk,
            str(tenant_id),
            "membership:manage",
            write=True,
            target_membership_id=str(membership_id),
        ) as context:
            request.authorized_tenant_context = context
            payload = MembershipPatch(data=request.data)
            payload.is_valid(raise_exception=True)
            values = payload.validated_data
            request.audit_action = (
                "membership.change_role" if "role" in values else "membership.change_status"
            )
            repository = DjangoMembershipManagement()
            UpdateMembership(repository).execute(
                context,
                membership_id,
                MembershipRole(values["role"]) if "role" in values else None,
                MembershipStatus(values["status"]) if "status" in values else None,
            )
            return Response(ManagedMembershipResponse(repository.get(context, membership_id)).data)


@method_decorator(never_cache, name="dispatch")
class InvitationCreateView(APIView):
    @extend_schema(
        request=InvitationRequest,
        parameters=[CSRF_HEADER, RETRY, CORRELATION],
        responses={202: InvitationResult, **ERROR_RESPONSES},
        examples=[
            OpenApiExample(
                "Synthetic invitation",
                value={"email": "operator@example.com", "role": "OPERATOR"},
                request_only=True,
            )
        ],
        description="Manager session, CSRF, membership:manage. Generic receipt; delivery after commit is not guaranteed. Reissue revokes pending tokens. X-Correlation-ID header propagated.",
    )
    def post(self, request, tenant_id):
        request.audit_action = "invitation.create"
        with authorized_operation(
            request.user.pk, str(tenant_id), "membership:manage", write=False
        ) as preliminary:
            payload = InvitationRequest(data=request.data)
            payload.is_valid(raise_exception=True)
            # This scope proves authorization of the quota attempt only. Mutations
            # still receive their separate, locked authorized_tenant_context below.
            request.invitation_attempt_context = preliminary
            RedisInvitationRateLimiter().issue(request.user.pk, str(preliminary.tenant_id))
        # Redis/network work precedes business locks; authorization is checked again.
        with authorized_operation(
            request.user.pk, str(tenant_id), "membership:manage", write=True
        ) as context:
            request.authorized_tenant_context = context
            CreateInvitation(DjangoInvitations()).execute(
                context,
                payload.validated_data["email"],
                MembershipRole(payload.validated_data["role"]),
            )
        return Response({"detail": "Invitation request received."}, status=202)


@method_decorator(never_cache, name="dispatch")
class InvitationAcceptView(APIView):
    permission_classes = (AllowAny,)

    @method_decorator(csrf_protect)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    @extend_schema(
        request=PolymorphicProxySerializer(
            component_name="InvitationAcceptance",
            serializers=[ExistingInvitationAcceptance, NewInvitationAcceptance],
            resource_type_field_name=None,
        ),
        parameters=[CSRF_HEADER, RETRY, CORRELATION],
        responses={201: InvitationResult, **ERROR_RESPONSES},
        examples=[
            OpenApiExample(
                "New identity",
                value={
                    "token": "<synthetic-invitation-token>",
                    "username": "operator.alfa",
                    "password": "<strong-password>",
                },
                request_only=True,
            ),
            OpenApiExample(
                "Existing authenticated identity",
                value={"token": "<synthetic-invitation-token>"},
                request_only=True,
            ),
        ],
        description="CSRF required for both flows. New identity: token, username, password; email comes from invitation. Existing identity: authenticated session and token only, matching persisted email. No automatic login. Generic 400 for unusable invitation. X-Correlation-ID propagated.",
    )
    def post(self, request):
        request.audit_action = "invitation.accept"
        actor_id = request.user.pk if request.user.is_authenticated else None
        serializer = (
            ExistingInvitationAcceptance if actor_id is not None else NewInvitationAcceptance
        )
        payload = serializer(data=request.data)
        payload.is_valid(raise_exception=True)
        values = payload.validated_data
        RedisInvitationRateLimiter().accept(
            token_digest(values["token"]), request.META.get("REMOTE_ADDR", "unknown")
        )
        AcceptInvitation(DjangoInvitations()).execute(actor_id=actor_id, **values)
        return Response({"detail": "Invitation accepted. Use the normal login flow."}, status=201)
