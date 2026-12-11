from dataclasses import asdict

from django.db import DatabaseError, IntegrityError
from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from modules.audit.domain.exceptions import AuditUnavailableError, AuditValidationError
from modules.debts.domain.exceptions import (
    BalanceConflictError,
    ContractNotFoundError,
    CustomerKeyUnavailableError,
    CustomerNotFoundError,
    DebtNotFoundError,
    DuplicateContractError,
    DuplicateCustomerError,
    DuplicateDebtError,
    DuplicatePortfolioError,
    FinancialRelationshipError,
    FinancialStateUnavailableError,
    InactivePortfolioCreditorError,
    InvalidCustomerError,
    InvalidFinancialError,
    InvalidPortfolioError,
    PortfolioNotFoundError,
)
from modules.debts.domain.import_errors import ImportFailureError, InvalidImportError
from modules.identity.domain.exceptions import (
    AccessDeniedError,
    InvalidCredentialsError,
    InvalidMembershipError,
    InvitationLimitedError,
    InvitationUnavailableError,
    LastManagerError,
    LoginLimitedError,
    LoginUnavailableError,
)
from modules.identity.domain.invitations import InvalidInvitationError
from modules.identity.infrastructure.repositories.membership_management import (
    MembershipNotFoundError,
)
from modules.identity.infrastructure.security.audit import security_event
from modules.policy.domain.exceptions import (
    DuplicatePolicyError,
    InvalidPolicyError,
    PolicyNotFoundError,
    PolicyRelationshipError,
    PolicyStateUnavailableError,
    PolicyVersionConflictError,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    InvalidAttributesError,
    TenantNotFoundError,
    TenantSuspendedError,
)


def authorized_audit_tenant(request, attribute="authorized_tenant_context"):
    # Set by the HTTP adapter only after authorized_operation yields its validated
    # context (including locked revalidation for writes). Never reconstruct from URL.
    selected = getattr(request, attribute, None)
    if (
        isinstance(selected, TenantContext)
        and request._request.user.is_authenticated
        and selected.actor_id == request._request.user.pk
    ):
        return selected.tenant_id
    return None


def exception_handler(exc, context):
    if isinstance(exc, (InvalidImportError, ImportFailureError)):
        request = context["request"]
        user = request._request.user
        selected = getattr(request, "authorized_tenant_context", None)
        status = 400 if isinstance(exc, InvalidImportError) else exc.status
        security_event(
            "import.complete",
            actor_id=user.pk if user.is_authenticated else None,
            tenant_id=selected.tenant_id if isinstance(selected, TenantContext) else None,
            result="limited"
            if status == 429
            else (
                "rate_limiter_unavailable"
                if isinstance(exc, ImportFailureError) and exc.code == "import_limiter_unavailable"
                else "persistence_failure"
                if status == 503
                else "rejected"
            ),
        )
        data: dict[str, object] = {
            "code": "invalid_import" if isinstance(exc, InvalidImportError) else exc.code,
            "detail": "Import rejected.",
        }
        if isinstance(exc, InvalidImportError):
            data.update(errors=[asdict(error) for error in exc.errors], truncated=exc.truncated)
        headers = (
            {"Retry-After": str(exc.retry_after)}
            if isinstance(exc, ImportFailureError) and exc.retry_after
            else {}
        )
        return Response(data, status=status, headers=headers)

    if isinstance(exc, (PolicyVersionConflictError, PolicyStateUnavailableError)):
        request = context["request"]
        unavailable = isinstance(exc, PolicyStateUnavailableError)
        security_event(
            getattr(request, "audit_action", "access.denied"),
            actor_id=request._request.user.pk if request._request.user.is_authenticated else None,
            tenant_id=authorized_audit_tenant(request),
            result="persistence_failure" if unavailable else "rejected",
        )
        return Response(
            {
                "code": exc.code
                if isinstance(exc, PolicyVersionConflictError)
                else "policy_state_unavailable",
                "detail": "Policy history temporarily unavailable."
                if unavailable
                else "Policy operation rejected.",
            },
            status=503 if unavailable else 409,
        )
    if isinstance(exc, (BalanceConflictError, FinancialStateUnavailableError)):
        request = context["request"]
        unavailable = isinstance(exc, FinancialStateUnavailableError)
        security_event(
            getattr(request, "audit_action", "access.denied"),
            actor_id=request._request.user.pk if request._request.user.is_authenticated else None,
            tenant_id=authorized_audit_tenant(request),
            result="persistence_failure" if unavailable else "rejected",
        )
        return Response(
            {
                "code": exc.code
                if isinstance(exc, BalanceConflictError)
                else "financial_state_unavailable",
                "detail": "Financial state temporarily unavailable."
                if unavailable
                else "Balance update rejected.",
            },
            status=503 if unavailable else 409,
        )
    if isinstance(exc, (InvitationLimitedError, InvitationUnavailableError)):
        request = context["request"]
        security_event(
            request.audit_action,
            actor_id=request._request.user.pk if request._request.user.is_authenticated else None,
            result="limited"
            if isinstance(exc, InvitationLimitedError)
            else "rate_limiter_unavailable",
            tenant_id=authorized_audit_tenant(request, "invitation_attempt_context"),
        )
    if isinstance(
        exc, (AuditUnavailableError, DatabaseError, CustomerKeyUnavailableError)
    ) and context["request"].method in (
        "POST",
        "PATCH",
    ):
        request = context["request"]
        action = getattr(request, "audit_action", "access.denied")
        security_event(
            action,
            actor_id=request._request.user.pk if request._request.user.is_authenticated else None,
            result="persistence_failure",
            tenant_id=authorized_audit_tenant(request),
        )
    if isinstance(exc, AccessDeniedError):
        security_event(
            "access.denied", actor_id=context["request"]._request.user.pk, result=exc.reason
        )
        return Response({"code": "permission_denied", "detail": "Permission denied."}, status=403)
    mapping = (
        (PolicyNotFoundError, 404, "not_found", "Policy not found."),
        (DuplicatePolicyError, 409, "conflict", "Policy already exists for creditor."),
        (InvalidPolicyError, 400, "invalid_payload", "Invalid policy attributes."),
        (PolicyRelationshipError, 409, "conflict", "Resources incompatible or inactive."),
        (
            PolicyStateUnavailableError,
            503,
            "policy_state_unavailable",
            "Policy history temporarily unavailable.",
        ),
        (ContractNotFoundError, 404, "not_found", "Contract not found."),
        (DebtNotFoundError, 404, "not_found", "Debt not found."),
        (DuplicateContractError, 409, "conflict", "Contract already exists for creditor."),
        (DuplicateDebtError, 409, "conflict", "Debt already exists for creditor."),
        (InvalidFinancialError, 400, "invalid_payload", "Invalid financial attributes."),
        (FinancialRelationshipError, 409, "conflict", "Resources incompatible or inactive."),
        (PortfolioNotFoundError, 404, "not_found", "Portfolio not found."),
        (DuplicatePortfolioError, 409, "conflict", "Portfolio already exists for creditor."),
        (InactivePortfolioCreditorError, 409, "conflict", "Creditor is inactive."),
        (InvalidPortfolioError, 400, "invalid_payload", "Invalid portfolio attributes."),
        (
            CustomerKeyUnavailableError,
            503,
            "customer_identity_unavailable",
            "Customer identity temporarily unavailable.",
        ),
        (CustomerNotFoundError, 404, "not_found", "Customer not found."),
        (DuplicateCustomerError, 409, "conflict", "Customer already exists in tenant."),
        (InvalidCustomerError, 400, "invalid_payload", "Invalid customer attributes."),
        (InvitationLimitedError, 429, "invitation_limited", "Too many invitation attempts."),
        (
            InvitationUnavailableError,
            503,
            "invitation_unavailable",
            "Invitations temporarily unavailable.",
        ),
        (InvalidInvitationError, 400, "invitation_unavailable", "Invitation unavailable."),
        (InvalidMembershipError, 400, "invalid_payload", "Invalid membership change."),
        (LastManagerError, 409, "last_manager", "The last active manager is protected."),
        (MembershipNotFoundError, 404, "not_found", "Membership not found."),
        (AuditUnavailableError, 503, "audit_unavailable", "Audit temporarily unavailable."),
        (IntegrityError, 503, "persistence_unavailable", "Persistence temporarily unavailable."),
        (DatabaseError, 503, "persistence_unavailable", "Persistence temporarily unavailable."),
        (AuditValidationError, 400, "invalid_payload", "Invalid audit query."),
        (InvalidCredentialsError, 403, "invalid_credentials", "Invalid credentials."),
        (LoginUnavailableError, 503, "login_unavailable", "Login temporarily unavailable."),
        (LoginLimitedError, 429, "login_limited", "Too many login attempts."),
        (CreditorNotFoundError, 404, "not_found", "Creditor not found."),
        (DuplicateReferenceError, 409, "conflict", "External reference already exists."),
        (InvalidAttributesError, 400, "invalid_payload", "Invalid creditor attributes."),
        (TenantNotFoundError, 403, "permission_denied", "Permission denied."),
        (TenantSuspendedError, 403, "permission_denied", "Permission denied."),
    )
    for kind, status, code, detail in mapping:
        if isinstance(exc, kind):
            if isinstance(
                exc,
                (
                    CreditorNotFoundError,
                    MembershipNotFoundError,
                    CustomerNotFoundError,
                    PortfolioNotFoundError,
                    ContractNotFoundError,
                    DebtNotFoundError,
                    PolicyNotFoundError,
                ),
            ):
                security_event(
                    "access.denied",
                    actor_id=context["request"]._request.user.pk,
                    result="scope",
                    tenant_id=authorized_audit_tenant(context["request"]),
                )
            if isinstance(exc, (TenantNotFoundError, TenantSuspendedError)):
                security_event(
                    "access.denied",
                    actor_id=context["request"]._request.user.pk,
                    result="membership",
                )
            if isinstance(
                exc,
                (
                    DuplicatePolicyError,
                    InvalidPolicyError,
                    PolicyRelationshipError,
                    DuplicateReferenceError,
                    DuplicatePortfolioError,
                    DuplicateContractError,
                    DuplicateDebtError,
                    InvalidFinancialError,
                    FinancialRelationshipError,
                    InvalidPortfolioError,
                    InactivePortfolioCreditorError,
                    InvalidAttributesError,
                    DuplicateCustomerError,
                    InvalidCustomerError,
                ),
            ):
                action = getattr(context["request"], "audit_action", "access.denied")
                security_event(
                    action,
                    actor_id=context["request"]._request.user.pk,
                    result="duplicate"
                    if isinstance(
                        exc,
                        (
                            DuplicatePolicyError,
                            DuplicateReferenceError,
                            DuplicateCustomerError,
                            DuplicatePortfolioError,
                            DuplicateContractError,
                            DuplicateDebtError,
                        ),
                    )
                    else (
                        "rejected"
                        if hasattr(context["request"], "audit_action")
                        else "invalid_context"
                    ),
                    tenant_id=authorized_audit_tenant(context["request"]),
                )
            if isinstance(exc, (InvalidInvitationError, InvalidMembershipError, LastManagerError)):
                request = context["request"]
                security_event(
                    request.audit_action,
                    actor_id=request._request.user.pk
                    if request._request.user.is_authenticated
                    else None,
                    result="rejected",
                    tenant_id=authorized_audit_tenant(request),
                )
            headers = (
                {"Retry-After": str(exc.retry_after)} if isinstance(exc, LoginLimitedError) else {}
            )
            return Response({"code": code, "detail": detail}, status=status, headers=headers)
    response = drf_exception_handler(exc, context)
    if (
        response is not None
        and response.status_code in (400, 415)
        and getattr(context["request"], "audit_action", None)
        in (
            "import.complete",
            "policy.create",
            "policy.version.create",
            "policy.version.publish",
            "policy.status.change",
        )
    ):
        request = context["request"]
        security_event(
            request.audit_action,
            actor_id=request._request.user.pk if request._request.user.is_authenticated else None,
            tenant_id=authorized_audit_tenant(request),
            result="rejected",
        )
    if response is not None and response.status_code == 403:
        request = context["request"]
        actor = request._request.user.pk if request._request.user.is_authenticated else None
        security_event(
            "access.denied",
            actor_id=actor,
            result="csrf"
            if "CSRF" in str(getattr(exc, "detail", ""))
            else ("anonymous" if actor is None else "membership"),
        )
    if response is not None:
        code = "invalid_payload" if response.status_code == 400 else "permission_denied"
        if response.status_code not in (400, 403):
            code = getattr(exc, "default_code", "request_error")
        detail = (
            "Invalid request payload."
            if response.status_code == 400
            else str(getattr(exc, "detail", "Request rejected."))
        )
        response.data = {"code": code, "detail": detail}
    return response


def csrf_failure(request, reason=""):
    actor = getattr(request, "user", None)
    security_event(
        "access.denied",
        actor_id=actor.pk if actor and actor.is_authenticated else None,
        result="csrf",
    )
    return JsonResponse(
        {"code": "permission_denied", "detail": "CSRF verification failed."}, status=403
    )
