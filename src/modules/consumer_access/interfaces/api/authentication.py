from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission

from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.application.use_cases.access import ResolveConsumerContext
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore


class ConsumerSessionAuthentication(BaseAuthentication):
    def authenticate(self, request):
        if not settings.CONSUMER_ACCESS_ENABLED:
            raise ConsumerAccessError("consumer_access_unavailable", 503)
        context = ResolveConsumerContext(DjangoConsumerAccessStore()).execute(
            request.COOKIES.get(settings.CONSUMER_COOKIE_NAME, "")
        )
        request.consumer_context = context
        return context.principal, context


class ConsumerPermission(BasePermission):
    def has_permission(self, request, view):
        return type(request.auth) is ConsumerContext


class ConsumerCookieScheme(OpenApiAuthenticationExtension):
    target_class = ConsumerSessionAuthentication
    name = "consumerCookie"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": "negocia_consumer_session"}
