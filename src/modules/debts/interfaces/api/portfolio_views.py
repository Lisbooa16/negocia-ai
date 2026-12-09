from uuid import UUID

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.debts.application.ports.portfolio_repository import PortfolioFilters
from modules.debts.application.use_cases.create_portfolio import CreatePortfolio
from modules.debts.application.use_cases.get_portfolio import GetPortfolio
from modules.debts.application.use_cases.list_portfolios import ListPortfolios
from modules.debts.application.use_cases.update_portfolio import UpdatePortfolio
from modules.debts.domain.exceptions import PortfolioNotFoundError
from modules.debts.domain.portfolio import PortfolioStatus
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .portfolio_serializers import (
    CreatePortfolioRequest,
    PortfolioPageResponse,
    PortfolioQuery,
    PortfolioResponse,
    UpdatePortfolioRequest,
)

CORRELATION = OpenApiParameter(
    "X-Correlation-ID",
    UUID,
    OpenApiParameter.HEADER,
    response=True,
    description="Server-generated correlation identifier for this request.",
)


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters(), name="dispatch")
@method_decorator(sensitive_variables(), name="dispatch")
class PortfolioAPIView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        return response

    @staticmethod
    def portfolio_uuid(value):
        try:
            return UUID(value)
        except (ValueError, TypeError, AttributeError):
            raise PortfolioNotFoundError("Portfolio not found") from None


class PortfolioListView(PortfolioAPIView):
    @extend_schema(
        operation_id="portfolios_list",
        parameters=[PortfolioQuery, CORRELATION],
        responses={200: PortfolioPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Active Manager or Operator Membership. Session authentication. SQL pagination; unknown filters rejected.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, tenant_id, "portfolio:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = PortfolioQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            data = query.validated_data
            filters = PortfolioFilters(
                data.get("creditor_id"),
                PortfolioStatus(data["status"]) if "status" in data else None,
            )
            page = ListPortfolios(DjangoPortfolioRepository()).execute(
                context, filters, data["offset"], data["limit"]
            )
            return Response(PortfolioPageResponse(page).data)

    @extend_schema(
        request=CreatePortfolioRequest,
        responses={201: PortfolioResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. Active creditor in authorized tenant required. Duplicate reference per creditor returns 409; inactive creditor returns 409.",
        examples=[
            OpenApiExample(
                "Synthetic portfolio",
                value={
                    "creditor_id": "00000000-0000-4000-8000-000000000001",
                    "external_reference": "portfolio-001",
                    "name": "Carteira Exemplo",
                },
                request_only=True,
            )
        ],
    )
    def post(self, request, tenant_id):
        request.audit_action = "portfolio.create"
        with authorized_operation(
            request.user.pk, tenant_id, "portfolio:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreatePortfolioRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = CreatePortfolio(DjangoPortfolioRepository()).execute(
                context, **serializer.validated_data
            )
            return Response(PortfolioResponse(row).data, status=201)


class PortfolioDetailView(PortfolioAPIView):
    @extend_schema(
        responses={200: PortfolioResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Active Manager or Operator Membership. Session authentication. Missing and foreign IDs return identical 404 responses.",
    )
    def get(self, request, tenant_id, portfolio_id):
        with authorized_operation(
            request.user.pk, tenant_id, "portfolio:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            row = GetPortfolio(DjangoPortfolioRepository()).execute(
                context, self.portfolio_uuid(portfolio_id)
            )
            return Response(PortfolioResponse(row).data)

    @extend_schema(
        request=UpdatePortfolioRequest,
        responses={200: PortfolioResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. Only name/status may change; no-op preserves timestamp and adds no mutation event. Reactivation requires active creditor. Inactive creditors allow rename/inactivation and administrative reads.",
    )
    def patch(self, request, tenant_id, portfolio_id):
        request.audit_action = "portfolio.update"
        with authorized_operation(
            request.user.pk, tenant_id, "portfolio:update", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = UpdatePortfolioRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = UpdatePortfolio(DjangoPortfolioRepository()).execute(
                context, self.portfolio_uuid(portfolio_id), **serializer.validated_data
            )
            return Response(PortfolioResponse(row).data)
