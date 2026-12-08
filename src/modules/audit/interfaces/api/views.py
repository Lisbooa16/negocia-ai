from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.audit.application.query import AuditFilters, AuditPagination
from modules.audit.application.use_cases.list_audit_events import ListAuditEvents
from modules.audit.domain.enums import AuditAction, AuditOutcome
from modules.audit.infrastructure.repositories.events import DjangoAuditReader
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import ERROR_RESPONSES

from .serializers import AuditPageResponse, AuditQuery


@method_decorator(never_cache, name="dispatch")
class AuditListView(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        with authorized_operation(request.user.pk, kwargs["tenant_id"], "audit:read", write=False):
            pass

    @extend_schema(
        examples=[
            OpenApiExample(
                "Empty tenant history",
                value={"count": 0, "limit": 20, "offset": 0, "results": []},
                response_only=True,
            )
        ],
        parameters=[
            AuditQuery,
            OpenApiParameter("X-Correlation-ID", str, OpenApiParameter.HEADER, response=True),
        ],
        responses={
            200: AuditPageResponse,
            400: ERROR_RESPONSES[400],
            403: ERROR_RESPONSES[403],
            503: ERROR_RESPONSES[503],
        },
        description="Manager with active Membership only. Session authentication. Global events excluded. Ordered by occurred_at DESC, id DESC. Server-generated correlation header. Limit 1..100, offset >= 0.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(request.user.pk, tenant_id, "audit:read", write=False) as context:
            query = AuditQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            params = query.validated_data
            page = ListAuditEvents(DjangoAuditReader()).execute(
                context,
                AuditFilters(
                    action=AuditAction(params["action"]) if "action" in params else None,
                    outcome=AuditOutcome(params["outcome"]) if "outcome" in params else None,
                    occurred_from=params.get("occurred_from"),
                    occurred_to=params.get("occurred_to"),
                ),
                AuditPagination(params["limit"], params["offset"]),
            )
            return Response(AuditPageResponse(page).data)
