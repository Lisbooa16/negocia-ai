from uuid import UUID

from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.response import Response

from modules.debts.application.ports.debt_repository import DebtFilters
from modules.debts.application.use_cases.create_debt import CreateDebt
from modules.debts.application.use_cases.get_debt import GetDebt
from modules.debts.application.use_cases.list_debts import ListDebts
from modules.debts.domain.debt import DebtStatus
from modules.debts.domain.exceptions import DebtNotFoundError
from modules.debts.domain.monetary_amount import Currency
from modules.debts.infrastructure.repositories.django_debt_repository import DjangoDebtRepository
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .debt_serializers import CreateDebtRequest, DebtPageResponse, DebtQuery, DebtResponse
from .portfolio_views import CORRELATION, PortfolioAPIView


class DebtListView(PortfolioAPIView):
    @extend_schema(
        operation_id="debts_list",
        parameters=[DebtQuery, CORRELATION],
        responses={200: DebtPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Active Manager or Operator Membership. Session authentication. SQL pagination in created_at/id order. Unknown filters rejected; missing and external filters yield empty pages.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(request.user.pk, tenant_id, "debt:list", write=False) as context:
            request.authorized_tenant_context = context
            query = DebtQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            data = dict(query.validated_data)
            offset, limit = data.pop("offset"), data.pop("limit")
            if "status" in data:
                data["status"] = DebtStatus(data["status"])
            page = ListDebts(DjangoDebtRepository()).execute(
                context, DebtFilters(**data), offset, limit
            )
            return Response(DebtPageResponse(page).data)

    @extend_schema(
        request=CreateDebtRequest,
        responses={201: DebtResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. Active tenant/creditor and, for debt, active portfolio required. Duplicate or incompatible authorized resources: 409. Foreign resources: 404. Financial amounts are exact decimal strings; no rounding, exponents or JSON numbers. Mandatory audit and initial debt snapshot commit atomically.",
        examples=[
            OpenApiExample(
                "Synthetic debt",
                value={
                    "contract_id": "00000000-0000-4000-8000-000000000003",
                    "portfolio_id": "00000000-0000-4000-8000-000000000004",
                    "external_reference": "debt-001",
                    "original_amount": "5000.00",
                    "outstanding_amount": "5500.00",
                    "currency": "BRL",
                    "due_date": "2026-08-10",
                },
                request_only=True,
            )
        ],
    )
    def post(self, request, tenant_id):
        request.audit_action = "debt.create"
        with authorized_operation(request.user.pk, tenant_id, "debt:create", write=True) as context:
            request.authorized_tenant_context = context
            serializer = CreateDebtRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = dict(serializer.validated_data)
            data["currency"] = Currency(data["currency"])
            row = CreateDebt(DjangoDebtRepository()).execute(context, **data)
            return Response(DebtResponse(row).data, status=201)


class DebtDetailView(PortfolioAPIView):
    @extend_schema(
        responses={200: DebtResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Active Manager or Operator Membership. Session authentication. Missing and external IDs return identical 404. Historical resources remain readable after creditor/portfolio inactivation. No PATCH or DELETE.",
    )
    def get(self, request, tenant_id, debt_id):
        with authorized_operation(request.user.pk, tenant_id, "debt:read", write=False) as context:
            request.authorized_tenant_context = context
            try:
                resource_id = UUID(debt_id)
            except (TypeError, ValueError, AttributeError):
                raise DebtNotFoundError("Resource not found") from None
            row = GetDebt(DjangoDebtRepository()).execute(context, resource_id)
            return Response(DebtResponse(row).data)
