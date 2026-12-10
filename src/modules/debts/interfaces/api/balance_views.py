from uuid import UUID

from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.response import Response

from modules.debts.application.use_cases.list_balance_versions import ListBalanceVersions
from modules.debts.application.use_cases.update_debt_balance import UpdateDebtBalance
from modules.debts.domain.balance_update import BalanceUpdateCommand
from modules.debts.domain.balance_version import BalanceReason, BalanceSource
from modules.debts.domain.debt import DebtStatus
from modules.debts.domain.exceptions import DebtNotFoundError
from modules.debts.infrastructure.repositories.django_balance_repository import (
    DjangoBalanceRepository,
)
from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER

from .balance_serializers import (
    BalanceUpdateRequest,
    BalanceUpdateResponse,
    BalanceVersionPageResponse,
    BalanceVersionQuery,
)
from .portfolio_views import CORRELATION, PortfolioAPIView


def debt_uuid(value):
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise DebtNotFoundError("Debt not found") from None


class BalanceUpdateView(PortfolioAPIView):
    @extend_schema(
        request=BalanceUpdateRequest,
        responses={
            200: BalanceUpdateResponse,
            201: BalanceUpdateResponse,
            **BUSINESS_ERROR_RESPONSES,
        },
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager Membership; session and CSRF required. OPEN requires a changed positive decimal string and BALANCE_CORRECTION/CREDITOR_BALANCE_UPDATE. SETTLED requires zero and SETTLEMENT_CONFIRMED; this records an administrative settlement, without processing payment. CANCELLED omits the amount and preserves the locked balance; reasons CREDITOR_CANCELLATION/INVALID_DEBT. MANUAL or EXTERNAL is declared by the Manager. Terminal states cannot reopen. expected_version is a strict positive integer. The technical reference is an idempotency key per debt: equivalent canonical intent returns 200 with the original historical snapshot, including after later updates; creation returns 201. A different intent, stale version, terminal transition or no-op returns 409 (idempotency_conflict/version_conflict/invalid_transition/no_change). Only committed operations reserve keys. Missing/foreign debt: 404; invalid payload: 400; permission denied: 403; inconsistent financial projection, audit or persistence unavailable: sanitized 503. Inactive creditors/portfolios remain administratively updatable. Responses are private/no-store.",
        examples=[
            OpenApiExample(
                "Balance adjustment (repeat unchanged for HTTP 200 replay)",
                value={
                    "expected_version": 1,
                    "external_update_reference": "update-001",
                    "status": "OPEN",
                    "outstanding_amount": "4500.00",
                    "source": "EXTERNAL",
                    "reason_code": "CREDITOR_BALANCE_UPDATE",
                },
                request_only=True,
            )
        ],
    )
    def post(self, request, tenant_id, debt_id):
        request.audit_action = "debt.balance.update"
        with authorized_operation(
            request.user.pk, tenant_id, "debt:balance:update", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = BalanceUpdateRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            command = BalanceUpdateCommand(
                expected_version=data["expected_version"],
                external_update_reference=data["external_update_reference"],
                status=DebtStatus(data["status"]),
                outstanding_amount=data.get("outstanding_amount"),
                source=BalanceSource(data["source"]),
                reason_code=BalanceReason(data["reason_code"]),
            )
            result = UpdateDebtBalance(DjangoBalanceRepository()).execute(
                context, debt_uuid(debt_id), command
            )
            return Response(
                BalanceUpdateResponse(result).data, status=200 if result.replayed else 201
            )


class BalanceVersionListView(PortfolioAPIView):
    @extend_schema(
        parameters=[BalanceVersionQuery, CORRELATION],
        responses={200: BalanceVersionPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Active Manager or Operator Membership; session authentication. Descending version order with SQL offset/limit (default 20, max 100). Unknown filters rejected. Missing and foreign debts return identical 404. Initial previous fields are null. History remains available for inactive creditors/portfolios. Private/no-store, including errors. Suspended tenant denied.",
    )
    def get(self, request, tenant_id, debt_id):
        with authorized_operation(
            request.user.pk, tenant_id, "debt:history:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = BalanceVersionQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            page = ListBalanceVersions(DjangoBalanceRepository()).execute(
                context, debt_uuid(debt_id), **query.validated_data
            )
            return Response(BalanceVersionPageResponse(page).data)
