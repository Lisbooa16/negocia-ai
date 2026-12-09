from uuid import UUID

from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.response import Response

from modules.debts.application.ports.contract_repository import ContractFilters
from modules.debts.application.use_cases.create_contract import CreateContract
from modules.debts.application.use_cases.get_contract import GetContract
from modules.debts.application.use_cases.list_contracts import ListContracts
from modules.debts.domain.exceptions import ContractNotFoundError
from modules.debts.infrastructure.repositories.django_contract_repository import (
    DjangoContractRepository,
)
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .contract_serializers import (
    ContractPageResponse,
    ContractQuery,
    ContractResponse,
    CreateContractRequest,
)
from .portfolio_views import CORRELATION, PortfolioAPIView


class ContractListView(PortfolioAPIView):
    @extend_schema(
        operation_id="contracts_list",
        parameters=[ContractQuery, CORRELATION],
        responses={200: ContractPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Active Manager or Operator Membership. Session authentication. SQL pagination in created_at/id order. Unknown filters rejected; missing and external filters yield empty pages.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, tenant_id, "contract:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = ContractQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            data = dict(query.validated_data)
            offset, limit = data.pop("offset"), data.pop("limit")
            page = ListContracts(DjangoContractRepository()).execute(
                context, ContractFilters(**data), offset, limit
            )
            return Response(ContractPageResponse(page).data)

    @extend_schema(
        request=CreateContractRequest,
        responses={201: ContractResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. Active tenant/creditor and, for debt, active portfolio required. Duplicate or incompatible authorized resources: 409. Foreign resources: 404. Financial amounts are exact decimal strings; no rounding, exponents or JSON numbers. Mandatory audit and initial debt snapshot commit atomically.",
        examples=[
            OpenApiExample(
                "Synthetic contract",
                value={
                    "creditor_id": "00000000-0000-4000-8000-000000000001",
                    "customer_id": "00000000-0000-4000-8000-000000000002",
                    "external_reference": "contract-001",
                },
                request_only=True,
            )
        ],
    )
    def post(self, request, tenant_id):
        request.audit_action = "contract.create"
        with authorized_operation(
            request.user.pk, tenant_id, "contract:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreateContractRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = dict(serializer.validated_data)
            row = CreateContract(DjangoContractRepository()).execute(context, **data)
            return Response(ContractResponse(row).data, status=201)


class ContractDetailView(PortfolioAPIView):
    @extend_schema(
        responses={200: ContractResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Active Manager or Operator Membership. Session authentication. Missing and external IDs return identical 404. Historical resources remain readable after creditor/portfolio inactivation. No PATCH or DELETE.",
    )
    def get(self, request, tenant_id, contract_id):
        with authorized_operation(
            request.user.pk, tenant_id, "contract:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            try:
                resource_id = UUID(contract_id)
            except (TypeError, ValueError, AttributeError):
                raise ContractNotFoundError("Resource not found") from None
            row = GetContract(DjangoContractRepository()).execute(context, resource_id)
            return Response(ContractResponse(row).data)
