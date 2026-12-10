from io import BytesIO

from django.conf import settings
from django.db import DatabaseError
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.cache import patch_cache_control, patch_vary_headers
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.authentication import BaseAuthentication, CSRFCheck
from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.audit.domain.enums import AuditActorKind
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.service import record
from modules.consumer_access.application.use_cases.access import (
    ExchangeGrant,
    GetConsumerDebt,
    ListConsumerDebts,
    LogoutConsumer,
)
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.security.rate_limiter import RedisConsumerRateLimiter
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.identity.interfaces.api.serializers import CsrfResponse

from .authentication import ConsumerPermission, ConsumerSessionAuthentication
from .serializers import (
    ConsumerDebtPageResponse,
    ConsumerDebtResponse,
    ConsumerErrorResponse,
    ExchangeRequest,
    ExchangeResponse,
    PaginationRequest,
)

ERRORS = dict.fromkeys([400, 403, 404, 413, 429, 503], ConsumerErrorResponse)
HEADERS = [
    OpenApiParameter(
        "X-CSRFToken",
        str,
        OpenApiParameter.HEADER,
        description="Django CSRF token required for POST, together with CSRF cookie.",
    ),
    OpenApiParameter("Retry-After", int, OpenApiParameter.HEADER, response=[429]),
    OpenApiParameter("X-Correlation-ID", str, OpenApiParameter.HEADER, response=True),
]
DESCRIPTION = (
    "Unavailable until approved real identity verification and secure delivery are integrated. "
    "Independent HttpOnly negocia_consumer_session cookie, path /api/v1/consumer/, "
    "Secure in production, SameSite=Lax. No staff session or Bearer substitution. "
    "Private/no-store. Redis limits fail closed. Only own OPEN debts with active creditor "
    "and portfolio are visible; foreign, hidden and nonexistent UUIDs share 404."
)


class ConsumerView(APIView):
    audit_action = "consumer.access.request"
    authentication_classes: tuple[type[BaseAuthentication], ...] = ()
    permission_classes: tuple[type[BasePermission], ...] = (AllowAny,)
    parser_classes = (JSONParser,)

    def initial(self, request, *args, **kwargs):
        if not settings.CONSUMER_ACCESS_ENABLED:
            raise ConsumerAccessError("consumer_access_unavailable", 503)
        if request.method == "POST":
            # CSRF can access request.POST. Bound and rewind the raw Django stream
            # before either CSRF or DRF can parse it, including unsupported media types.
            length = request.META.get("CONTENT_LENGTH", "0") or "0"
            if not str(length).isdigit() or int(length) > 1024:
                raise ConsumerAccessError("request_too_large", 413)
            # Bound actual bytes too, including requests without Content-Length.
            request._request._body = request._request.read(1025)
            if len(request._request._body) > 1024:
                raise ConsumerAccessError("request_too_large", 413)
            request._request._stream = BytesIO(request._request._body)
            check = CSRFCheck(lambda req: HttpResponse())
            check.process_request(request._request)
            if check.process_view(request._request, lambda req: HttpResponse(), (), {}):
                raise ConsumerAccessError("csrf_failed", 403)
        super().initial(request, *args, **kwargs)

    def handle_exception(self, exc):
        persistence_failure = isinstance(exc, (AuditUnavailableError, DatabaseError))
        if persistence_failure:
            exc = ConsumerAccessError("consumer_access_unavailable", 503)
        if isinstance(exc, ParseError):
            exc = ConsumerAccessError("invalid_request", 400)
        elif isinstance(exc, APIException):
            # Keep framework failures out of the administrative identity error handler.
            exc = ConsumerAccessError("request_rejected", exc.status_code)
        if isinstance(exc, ConsumerAccessError):
            result = {
                "csrf_failed": "csrf",
                "invalid_credentials": "invalid_credentials",
                "rate_limited": "limited",
                "rate_limiter_unavailable": "rate_limiter_unavailable",
                "consumer_access_unavailable": "unavailable",
                "financial_state_unavailable": "persistence_failure",
                "not_found": "scope",
            }.get(exc.code, "persistence_failure" if exc.status == 503 else "rejected")
            if self.audit_action == "consumer.grant.consume" and exc.code == "invalid_request":
                result = "invalid_credentials"
            if persistence_failure:
                result = "persistence_failure"
            if (
                exc.code == "invalid_credentials"
                and self.audit_action in {"consumer.debt.list", "consumer.debt.read"}
                and not self.request.COOKIES.get(settings.CONSUMER_COOKIE_NAME)
            ):
                result = "anonymous"
            # No tenant or target is inferred from an untrusted submitted identifier.
            context = getattr(self.request, "consumer_context", None)
            if context is not None:
                p = context.principal
                record(
                    self.audit_action,
                    result=result,
                    actor_kind=AuditActorKind.CONSUMER,
                    consumer_actor_id=p.customer_id,
                    consumer_session_id=p.session_id,
                    tenant_id=p.tenant_id,
                )
            else:
                record(self.audit_action, result=result)
            response = Response({"code": exc.code}, status=exc.status)
            if exc.retry:
                response["Retry-After"] = str(exc.retry)
            return response
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        patch_cache_control(response, private=True, no_store=True, no_cache=True, max_age=0)
        patch_vary_headers(response, ("Cookie",))
        return response

    @staticmethod
    def context(request):
        credential = request.COOKIES.get(settings.CONSUMER_COOKIE_NAME, "")
        context = request.auth
        RedisConsumerRateLimiter().consume(
            credential, request.META.get("REMOTE_ADDR", "unknown"), reading=True
        )
        return context


class CsrfView(ConsumerView):
    @extend_schema(
        responses={200: CsrfResponse, **ERRORS},
        auth=[],
        parameters=HEADERS[2:],
        description=DESCRIPTION,
    )
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class ExchangeView(ConsumerView):
    audit_action = "consumer.grant.consume"

    @extend_schema(
        request=ExchangeRequest,
        responses={200: ExchangeResponse, **ERRORS},
        auth=[],
        parameters=HEADERS,
        description=DESCRIPTION + " One-use 256-bit grant in JSON body, never in URL.",
    )
    def post(self, request):
        serializer = ExchangeRequest(data=request.data)
        if not serializer.is_valid() or set(request.data) != {"token"}:
            raise ConsumerAccessError("invalid_request", 400)
        credential, expires_at = ExchangeGrant(
            DjangoConsumerAccessStore(), RedisConsumerRateLimiter()
        ).execute(serializer.validated_data["token"], request.META.get("REMOTE_ADDR", "unknown"))
        response = Response(
            ExchangeResponse({"authenticated": True, "expires_at": expires_at}).data
        )
        response.set_cookie(
            settings.CONSUMER_COOKIE_NAME,
            credential,
            max_age=max(0, int((expires_at - timezone.now()).total_seconds())),
            path=settings.CONSUMER_COOKIE_PATH,
            secure=settings.CONSUMER_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
        return response


class LogoutView(ConsumerView):
    audit_action = "consumer.session.logout"

    @extend_schema(
        request=None,
        responses={204: None, **ERRORS},
        auth=[],
        parameters=HEADERS,
        description=DESCRIPTION + " Idempotent consumer-only logout.",
    )
    def post(self, request):
        LogoutConsumer(DjangoConsumerAccessStore()).execute(
            request.COOKIES.get(settings.CONSUMER_COOKIE_NAME, "")
        )
        response = Response(status=204)
        response.set_cookie(
            settings.CONSUMER_COOKIE_NAME,
            "",
            max_age=0,
            expires="Thu, 01 Jan 1970 00:00:00 GMT",
            path=settings.CONSUMER_COOKIE_PATH,
            secure=settings.CONSUMER_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
        return response


class DebtListView(ConsumerView):
    audit_action = "consumer.debt.list"
    authentication_classes = (ConsumerSessionAuthentication,)
    permission_classes = (ConsumerPermission,)

    @extend_schema(
        operation_id="consumer_debts_list",
        responses={200: ConsumerDebtPageResponse, **ERRORS},
        parameters=[PaginationRequest, *HEADERS[1:]],
        description=DESCRIPTION,
    )
    def get(self, request):
        context = self.context(request)
        if set(request.query_params) - {"offset", "limit"}:
            raise ConsumerAccessError("invalid_query", 400)
        pagination = PaginationRequest(data=request.query_params)
        if not pagination.is_valid():
            raise ConsumerAccessError("invalid_pagination", 400)
        page = ListConsumerDebts(DjangoConsumerDebtReader()).execute(
            context, **pagination.validated_data
        )
        return Response(ConsumerDebtPageResponse(page).data)


class DebtDetailView(ConsumerView):
    audit_action = "consumer.debt.read"
    authentication_classes = (ConsumerSessionAuthentication,)
    permission_classes = (ConsumerPermission,)

    @extend_schema(
        responses={200: ConsumerDebtResponse, **ERRORS},
        parameters=HEADERS[1:],
        description=DESCRIPTION,
    )
    def get(self, request, debt_id):
        context = self.context(request)
        if request.query_params:
            raise ConsumerAccessError("invalid_query", 400)
        debt = GetConsumerDebt(DjangoConsumerDebtReader()).execute(context, debt_id)
        return Response(ConsumerDebtResponse(debt).data)
