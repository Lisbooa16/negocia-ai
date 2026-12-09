from uuid import UUID

from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.get_creditor import GetCreditor
from modules.tenancy.application.use_cases.list_creditors_page import ListCreditorsPage
from modules.tenancy.application.use_cases.update_creditor import UpdateCreditor
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

from .serializers import (
    CreateCreditorRequest,
    CreditorPageResponse,
    CreditorResponse,
    PageQuery,
    UpdateCreditorRequest,
)


class CreditorListView(APIView):
    @extend_schema(
        operation_id="creditors_list",
        parameters=[PageQuery],
        responses={200: CreditorPageResponse, **BUSINESS_ERROR_RESPONSES},
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, tenant_id, "creditor:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = PageQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            params = query.validated_data
            status = CreditorStatus(params["status"]) if "status" in params else None
            rows, count = ListCreditorsPage(DjangoCreditorRepository()).execute(
                context,
                status,
                params["offset"],
                params["limit"],
            )
            return Response(
                CreditorPageResponse(
                    {
                        "count": count,
                        "results": rows,
                        "offset": params["offset"],
                        "limit": params["limit"],
                    }
                ).data
            )

    @extend_schema(
        request=CreateCreditorRequest,
        responses={201: CreditorResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER],
        examples=[
            OpenApiExample(
                "Synthetic creditor",
                value={
                    "external_reference": "banco-a",
                    "legal_name": "Banco A S.A.",
                    "display_name": "Banco A",
                },
                request_only=True,
            )
        ],
        description="Manager only. Session cookie and X-CSRFToken required. Unknown/body tenant fields rejected.",
    )
    def post(self, request, tenant_id):
        request.audit_action = "creditor.create"
        with authorized_operation(
            request.user.pk, tenant_id, "creditor:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreateCreditorRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            creditor = CreateCreditor(DjangoTenantRepository(), DjangoCreditorRepository()).execute(
                context,
                **serializer.validated_data,
            )
            return Response(CreditorResponse(creditor).data, status=201)


class CreditorDetailView(APIView):
    @staticmethod
    def creditor_uuid(value):
        try:
            return UUID(value)
        except (ValueError, TypeError, AttributeError) as exc:
            raise NotFound("Creditor not found.") from exc

    @extend_schema(responses={200: CreditorResponse, **BUSINESS_ERROR_RESPONSES})
    def get(self, request, tenant_id, creditor_id):
        with authorized_operation(
            request.user.pk, tenant_id, "creditor:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            row = GetCreditor(DjangoCreditorRepository()).execute(
                context, self.creditor_uuid(creditor_id)
            )
            return Response(CreditorResponse(row).data)

    @extend_schema(
        request=UpdateCreditorRequest,
        responses={200: CreditorResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER],
        description="Manager only. Session cookie and X-CSRFToken required. Atomic update; identifiers and external_reference are immutable.",
    )
    def patch(self, request, tenant_id, creditor_id):
        request.audit_action = "creditor.update"
        with authorized_operation(
            request.user.pk, tenant_id, "creditor:update", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = UpdateCreditorRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = UpdateCreditor(DjangoTenantRepository(), DjangoCreditorRepository()).execute(
                context,
                self.creditor_uuid(creditor_id),
                **serializer.validated_data,
            )
            return Response(CreditorResponse(row).data)
