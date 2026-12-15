from django.conf import settings
from django.contrib.auth import logout
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.cache import patch_vary_headers
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.identity.application.use_cases.authenticate_user import AuthenticateUser
from modules.identity.domain.exceptions import (
    InvalidCredentialsError,
    LoginLimitedError,
    LoginUnavailableError,
)
from modules.identity.infrastructure.authentication.django_authentication import (
    DjangoAuthentication,
)
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.identity.infrastructure.security.audit import security_event
from modules.identity.infrastructure.security.login_rate_limiter import RedisLoginRateLimiter

from .serializers import (
    AUTH_ERROR_RESPONSES,
    CSRF_HEADER,
    ERROR_RESPONSES,
    CsrfResponse,
    LoginRequest,
    LoginResponse,
    MeResponse,
)


@method_decorator(never_cache, name="dispatch")
class CsrfView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    @extend_schema(
        responses={200: CsrfResponse},
        auth=[],
        description="Obtain a masked CSRF token and cookie. Fetch again after login (token rotates).",
    )
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


@method_decorator(never_cache, name="dispatch")
class LoginView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    @method_decorator(csrf_protect)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    @extend_schema(
        request=LoginRequest,
        responses={200: LoginResponse, **AUTH_ERROR_RESPONSES},
        parameters=[
            CSRF_HEADER,
            OpenApiParameter(
                "Retry-After",
                int,
                OpenApiParameter.HEADER,
                response=[429],
                description="Seconds until an exceeded quota expires.",
            ),
        ],
        examples=[
            OpenApiExample(
                "Synthetic credentials",
                value={"username": "operator.alfa", "password": "example-password"},
                request_only=True,
            )
        ],
        auth=[],
        description="Requires CSRF cookie and X-CSRFToken, including anonymous clients. Sets HttpOnly session cookie; rotates session and CSRF. Invalid credentials: 403.",
    )
    def post(self, request):
        request.audit_action = "auth.login"
        serializer = LoginRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        authentication = DjangoAuthentication()
        try:
            identity = AuthenticateUser(authentication, RedisLoginRateLimiter()).execute(
                serializer.validated_data["username"],
                serializer.validated_data["password"],
                request.META.get("REMOTE_ADDR", "unknown"),
            )
            previous_session_key = request.session.session_key
            try:
                with transaction.atomic():
                    authentication.establish_session(request, identity)
                    request.session.save()
                    security_event("auth.login", actor_id=identity.user_id)
                # Session was saved with the event. Prevent a second response-phase write.
                request.session.modified = False
            except AuditUnavailableError:
                if previous_session_key:
                    request.session.delete(previous_session_key)
                logout(request)
                raise
        except (InvalidCredentialsError, LoginLimitedError, LoginUnavailableError) as exc:
            result = (
                "limited"
                if isinstance(exc, LoginLimitedError)
                else ("unavailable" if isinstance(exc, LoginUnavailableError) else "rejected")
            )
            security_event("auth.login", result=result)
            raise
        response = Response({"username": identity.username, "authenticated": True})
        response.set_cookie(
            settings.SESSION_COOKIE_NAME,
            request.session.session_key,
            max_age=request.session.get_expiry_age(),
            domain=settings.SESSION_COOKIE_DOMAIN,
            path=settings.SESSION_COOKIE_PATH,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=settings.SESSION_COOKIE_HTTPONLY,
            samesite=settings.SESSION_COOKIE_SAMESITE,  # type: ignore[arg-type]
        )
        patch_vary_headers(response, ("Cookie",))
        return response


@method_decorator(never_cache, name="dispatch")
class LogoutView(APIView):
    @extend_schema(
        request=None,
        parameters=[CSRF_HEADER],
        responses={204: None, 403: ERROR_RESPONSES[403]},
        description="Authenticated session and X-CSRFToken required. Invalidates the session.",
    )
    def post(self, request):
        actor_id = request.user.pk
        logout(request)
        security_event("auth.logout", actor_id=actor_id)
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class MeView(APIView):
    @extend_schema(responses={200: MeResponse, 403: ERROR_RESPONSES[403]})
    def get(self, request):
        memberships = DjangoMembershipRepository().list_active(request.user.pk)
        return Response(
            MeResponse({"username": request.user.username, "memberships": memberships}).data
        )


@method_decorator(never_cache, name="dispatch")
class ContextView(APIView):
    """Effective UI capabilities; resource APIs still authorize every operation."""

    from .serializers import ContextResponse

    @extend_schema(responses={200: ContextResponse, 403: ERROR_RESPONSES[403]})
    def get(self, request):
        from modules.identity.domain.permissions import ROLE_PERMISSIONS

        from .serializers import ContextResponse

        memberships = DjangoMembershipRepository().list_active(request.user.pk)
        rows = [
            {
                "tenant_id": row.tenant_id,
                "tenant_name": row.tenant_name,
                "role": row.role,
                "permissions": sorted(ROLE_PERMISSIONS.get(row.role, ())),
            }
            for row in memberships
        ]
        response = Response(
            ContextResponse({"username": request.user.username, "memberships": rows}).data
        )
        response["Cache-Control"] = "no-store, private"
        patch_vary_headers(response, ("Cookie",))
        return response
