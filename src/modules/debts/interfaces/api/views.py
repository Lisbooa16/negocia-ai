from uuid import UUID

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.debts.application.use_cases.create_customer import CreateCustomer
from modules.debts.application.use_cases.get_customer import GetCustomer
from modules.debts.application.use_cases.list_customers import ListCustomers
from modules.debts.application.use_cases.update_customer import UpdateCustomer
from modules.debts.domain.exceptions import CustomerNotFoundError
from modules.debts.infrastructure.repositories.django_customer_repository import (
    DjangoCustomerRepository,
)
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import HMACCPFFingerprinter
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .serializers import (
    CreateCustomerRequest,
    CustomerPageResponse,
    CustomerResponse,
    PageQuery,
    UpdateCustomerRequest,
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
class CustomerAPIView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        return response

    @staticmethod
    def customer_uuid(value):
        try:
            return UUID(value)
        except (ValueError, TypeError, AttributeError):
            raise CustomerNotFoundError("Customer not found") from None


class CustomerListView(CustomerAPIView):
    @extend_schema(
        operation_id="customers_list",
        parameters=[PageQuery, CORRELATION],
        responses={200: CustomerPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Active Manager or Operator Membership. Session authentication. SQL pagination; unknown filters rejected.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, tenant_id, "customer:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = PageQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            page = ListCustomers(DjangoCustomerRepository()).execute(
                context, **query.validated_data
            )
            return Response(CustomerPageResponse(page).data)

    @extend_schema(
        request=CreateCustomerRequest,
        responses={201: CustomerResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. CPF is write-only, mathematically validated; it does not establish civil identity. Dedicated key must be initialized. Duplicate identity returns 409.",
        examples=[
            OpenApiExample(
                "Synthetic customer",
                value={"full_name": "Consumidor Exemplo", "cpf": "00000000191"},
                request_only=True,
            )
        ],
    )
    def post(self, request, tenant_id):
        request.audit_action = "customer.create"
        with authorized_operation(
            request.user.pk, tenant_id, "customer:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreateCustomerRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = CreateCustomer(DjangoCustomerRepository(), HMACCPFFingerprinter()).execute(
                context, **serializer.validated_data
            )
            return Response(CustomerResponse(row).data, status=201)


class CustomerDetailView(CustomerAPIView):
    @extend_schema(
        responses={200: CustomerResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CORRELATION],
        description="Active Manager or Operator Membership. Session authentication. Missing and foreign IDs return identical 404 responses.",
    )
    def get(self, request, tenant_id, customer_id):
        with authorized_operation(
            request.user.pk, tenant_id, "customer:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            row = GetCustomer(DjangoCustomerRepository()).execute(
                context, self.customer_uuid(customer_id)
            )
            return Response(CustomerResponse(row).data)

    @extend_schema(
        request=UpdateCustomerRequest,
        responses={200: CustomerResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager only. Session cookie and X-CSRFToken required. Only full_name may change; no-op preserves timestamp and adds no mutation event. Identity correction requires a future authorized, audited procedure.",
    )
    def patch(self, request, tenant_id, customer_id):
        request.audit_action = "customer.update"
        with authorized_operation(
            request.user.pk, tenant_id, "customer:update", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = UpdateCustomerRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = UpdateCustomer(DjangoCustomerRepository()).execute(
                context, self.customer_uuid(customer_id), **serializer.validated_data
            )
            return Response(CustomerResponse(row).data)
