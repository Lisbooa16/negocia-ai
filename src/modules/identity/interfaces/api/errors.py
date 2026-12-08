from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from modules.identity.domain.exceptions import (
    AccessDeniedError,
    InvalidCredentialsError,
    LoginLimitedError,
    LoginUnavailableError,
)
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    InvalidAttributesError,
    TenantNotFoundError,
    TenantSuspendedError,
)


def exception_handler(exc, context):
    if isinstance(exc, AccessDeniedError):
        security_event("access.denied", actor_id=context["request"].user.pk, result=exc.reason)
        return Response({"code": "permission_denied", "detail": "Permission denied."}, status=403)
    mapping = (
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
            if isinstance(exc, CreditorNotFoundError):
                security_event("access.denied", actor_id=context["request"].user.pk, result="scope")
            headers = (
                {"Retry-After": str(exc.retry_after)} if isinstance(exc, LoginLimitedError) else {}
            )
            return Response({"code": code, "detail": detail}, status=status, headers=headers)
    response = drf_exception_handler(exc, context)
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
    return JsonResponse(
        {"code": "permission_denied", "detail": "CSRF verification failed."}, status=403
    )
