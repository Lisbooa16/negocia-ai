from uuid import UUID

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.identity.infrastructure.security.authorized_operation import authorized_operation
from modules.identity.interfaces.api.serializers import BUSINESS_ERROR_RESPONSES, CSRF_HEADER
from modules.policy.application.ports.policy_repository import PolicyFilters
from modules.policy.application.use_cases.change_policy_status import ChangePolicyStatus
from modules.policy.application.use_cases.create_policy import CreatePolicy
from modules.policy.application.use_cases.create_policy_version import CreatePolicyVersion
from modules.policy.application.use_cases.get_policy import GetPolicy
from modules.policy.application.use_cases.get_policy_version import GetPolicyVersion
from modules.policy.application.use_cases.list_policies import ListPolicies
from modules.policy.application.use_cases.list_policy_versions import ListPolicyVersions
from modules.policy.application.use_cases.publish_policy_version import PublishPolicyVersion
from modules.policy.application.version_commands import CreateVersionCommand, VersionFilters
from modules.policy.domain.exceptions import PolicyNotFoundError
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import PolicyVersionStatus
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)

from .serializers import (
    ChangeStatusRequest,
    CreatePolicyRequest,
    CreateVersionRequest,
    PolicyPageResponse,
    PolicyQuery,
    PolicyResponse,
    PublicationResponse,
    PublishVersionRequest,
    VersionPageResponse,
    VersionQuery,
    VersionResponse,
)

CORRELATION = OpenApiParameter(
    "X-Correlation-ID",
    UUID,
    OpenApiParameter.HEADER,
    response=True,
    description="Server-generated request correlation ID.",
)


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters(), name="dispatch")
@method_decorator(sensitive_variables(), name="dispatch")
class PolicyAPIView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        return response


class PolicyListView(PolicyAPIView):
    @extend_schema(
        operation_id="policies_list",
        parameters=[PolicyQuery, CORRELATION],
        responses={200: PolicyPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager/Operator active Membership and staff session. SQL pagination ordered by created_at,id. Unknown or repeated filters rejected. Missing/foreign UUID filters return empty pages. Omitted portfolio_id means all scopes; no null-scope filter. Historical inactive parents allowed. Latest revision may be DRAFT and is not applicable.",
    )
    def get(self, request, tenant_id):
        with authorized_operation(
            request.user.pk, tenant_id, "policy:list", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = PolicyQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            data = query.validated_data
            filters = PolicyFilters(
                data.get("creditor_id"), data.get("portfolio_id"), data.get("enabled")
            )
            page = ListPolicies(DjangoPolicyRepository()).execute(
                context, filters, data["offset"], data["limit"]
            )
            return Response(PolicyPageResponse(page).data)

    @extend_schema(
        operation_id="policies_create",
        request=CreatePolicyRequest,
        responses={201: PolicyResponse, **BUSINESS_ERROR_RESPONSES},
        parameters=[CSRF_HEADER, CORRELATION],
        description="Active Manager, session cookie and X-CSRFToken required. Creates enabled policy and immutable V1 DRAFT atomically with audit. Null portfolio_id is creditor-wide scope. Active tenant/creditor/optional portfolio required. Duplicate reference or inactive/incompatible parents: 409; missing/foreign parent: 404. Decimal strings only. No publication or negotiation applicability.",
        examples=[
            OpenApiExample(
                "Synthetic creditor policy",
                request_only=True,
                value={
                    "creditor_id": "00000000-0000-4000-8000-000000000001",
                    "portfolio_id": None,
                    "external_reference": "credit-card-standard",
                    "name": "Política padrão",
                    "priority": 100,
                    "terms": {
                        "discount_min_pct": "0.00",
                        "discount_initial_pct": "10.00",
                        "discount_max_pct": "50.00",
                        "max_installments": 24,
                        "min_installment_amount": "50.00",
                        "min_down_payment_pct": "10.00",
                        "first_payment_max_days": 15,
                        "offer_expiry_hours": 48,
                        "currency": "BRL",
                    },
                    "criteria": {"min_overdue_days": 90, "min_outstanding_amount": "500.00"},
                },
            )
        ],
    )
    def post(self, request, tenant_id):
        request.audit_action = "policy.create"
        with authorized_operation(
            request.user.pk, tenant_id, "policy:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreatePolicyRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = dict(serializer.validated_data)
            data["terms"] = PolicyTerms(**data["terms"])
            data["criteria"] = SelectionCriteria(**data["criteria"])
            aggregate = CreatePolicy(DjangoPolicyRepository()).execute(context, **data)
            return Response(PolicyResponse(aggregate).data, status=201)


class PolicyDetailView(PolicyAPIView):
    @extend_schema(
        operation_id="policies_retrieve",
        parameters=[CORRELATION],
        responses={200: PolicyResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager/Operator active Membership and staff session. Tenant-scoped lookup; missing/foreign IDs return equivalent 404. Historical inactive parents allowed. latest_version means latest revision, not published/effective policy. No consumer access.",
    )
    def get(self, request, tenant_id, policy_id):
        with authorized_operation(
            request.user.pk, tenant_id, "policy:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            try:
                selected = UUID(policy_id)
            except (TypeError, ValueError, AttributeError):
                raise PolicyNotFoundError("Policy not found") from None
            result = GetPolicy(DjangoPolicyRepository()).execute(context, selected)
            return Response(PolicyResponse(result).data)


class VersionListView(PolicyAPIView):
    @extend_schema(
        operation_id="policy_versions_list",
        parameters=[VersionQuery, CORRELATION],
        responses={200: VersionPageResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager/Operator session and active Membership. SQL pagination by version DESC; offset >=0, limit 20 (max 100). Optional DRAFT/PUBLISHED status. Unknown/repeated parameters rejected. Disabled policies/inactive parents allowed. No consumer or superuser bypass.",
    )
    def get(self, request, tenant_id, policy_id):
        with authorized_operation(
            request.user.pk, tenant_id, "policy:version:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            query = VersionQuery(data=request.query_params)
            query.is_valid(raise_exception=True)
            data = query.validated_data
            filters = VersionFilters(
                PolicyVersionStatus(data["status"]) if "status" in data else None
            )
            page = ListPolicyVersions(DjangoPolicyRepository()).execute(
                context,
                selected_uuid(policy_id),
                filters,
                data["offset"],
                data["limit"],
            )
            return Response(VersionPageResponse(page).data)

    @extend_schema(
        operation_id="policy_versions_create",
        request=CreateVersionRequest,
        parameters=[CSRF_HEADER, CORRELATION],
        responses={201: VersionResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager session, CSRF and active tenant/parents required. Creates complete immutable DRAFT snapshot; no inherited terms. Strict expected_latest_version checked under lock: 409 version_conflict or version_limit_reached. Disabled policy allowed. Publication is explicit. Decimal strings and timezone-aware dates required.",
    )
    def post(self, request, tenant_id, policy_id):
        request.audit_action = "policy.version.create"
        with authorized_operation(
            request.user.pk, tenant_id, "policy:version:create", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = CreateVersionRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = dict(serializer.validated_data)
            data["terms"] = PolicyTerms(**data["terms"])
            data["criteria"] = SelectionCriteria(**data["criteria"])
            version = CreatePolicyVersion(DjangoPolicyRepository()).execute(
                context,
                selected_uuid(policy_id),
                CreateVersionCommand(**data),
            )
            return Response(VersionResponse(version).data, status=201)


class VersionDetailView(PolicyAPIView):
    @extend_schema(
        operation_id="policy_versions_retrieve",
        parameters=[CORRELATION],
        responses={200: VersionResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager/Operator session. Scoped simultaneously to tenant, policy and version; missing/foreign IDs yield equivalent 404. Historical disabled policies and inactive parents allowed. Snapshot omits creator identity. No PATCH/DELETE.",
    )
    def get(self, request, tenant_id, policy_id, version_id):
        with authorized_operation(
            request.user.pk, tenant_id, "policy:version:read", write=False
        ) as context:
            request.authorized_tenant_context = context
            version = GetPolicyVersion(DjangoPolicyRepository()).execute(
                context,
                selected_uuid(policy_id),
                selected_uuid(version_id),
            )
            return Response(VersionResponse(version).data)


class VersionPublishView(PolicyAPIView):
    @extend_schema(
        operation_id="policy_versions_publish",
        request=PublishVersionRequest,
        parameters=[CSRF_HEADER, CORRELATION],
        responses={200: PublicationResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager session and CSRF. Empty JSON object only. Publishes latest DRAFT with mandatory atomic audit. Null effective_from resolves to publication time; explicit future start preserved. Half-open validity, no retroactivity or revival of superseded versions. 409 draft_superseded, publication_retroactive, invalid_effective_interval, publication_order_conflict, policy_disabled. Replay by version ID checks current authorization but allows disabled policy/inactive parents; timestamps/audit unchanged. 503 policy_state_unavailable for corrupt history.",
    )
    def post(self, request, tenant_id, policy_id, version_id):
        request.audit_action = "policy.version.publish"
        with authorized_operation(
            request.user.pk, tenant_id, "policy:version:publish", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = PublishVersionRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            result = PublishPolicyVersion(DjangoPolicyRepository()).execute(
                context,
                selected_uuid(policy_id),
                selected_uuid(version_id),
            )
            return Response(PublicationResponse(result).data)


class PolicyStatusView(PolicyAPIView):
    @extend_schema(
        operation_id="policies_change_status",
        request=ChangeStatusRequest,
        parameters=[CSRF_HEADER, CORRELATION],
        responses={200: PolicyResponse, **BUSINESS_ERROR_RESPONSES},
        description="Manager session and CSRF. Strict JSON enabled boolean only. Disabling preserves snapshots and publication history; allowed with inactive parents. Enabling requires active parents; does not publish or restart validity. Same value returns 200 without mutation/audit. latest_version remains latest registered revision.",
    )
    def patch(self, request, tenant_id, policy_id):
        request.audit_action = "policy.status.change"
        with authorized_operation(
            request.user.pk, tenant_id, "policy:manage", write=True
        ) as context:
            request.authorized_tenant_context = context
            serializer = ChangeStatusRequest(data=request.data)
            serializer.is_valid(raise_exception=True)
            result = ChangePolicyStatus(DjangoPolicyRepository()).execute(
                context,
                selected_uuid(policy_id),
                serializer.validated_data["enabled"],
            )
            return Response(PolicyResponse(result).data)


def selected_uuid(value):
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise PolicyNotFoundError("Policy version not found") from None
