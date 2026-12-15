from django.conf import settings
from django.urls import URLPattern, URLResolver, include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from modules.reporting.views import RecoveryView

from .health import liveness, readiness

api_patterns: list[URLPattern | URLResolver] = [
    path("tenants/<str:tenant_id>/dashboard/recovery/", RecoveryView.as_view()),
    path("consumer/", include("modules.payments.interfaces.api.urls")),
    path("payments/", include("modules.payments.interfaces.api.webhook")),
    path("consumer/", include("modules.agreements.interfaces.api.urls")),
    path("tenants/", include("modules.negotiation.interfaces.api.staff_urls")),
    path("consumer/", include("modules.negotiation.interfaces.api.urls")),
    path("tenants/", include("modules.policy.interfaces.api.urls")),
    path("consumer/", include("modules.consumer_access.interfaces.api.urls")),
    path("tenants/", include("modules.debts.interfaces.api.urls")),
    path("tenants/", include("modules.identity.interfaces.api.management_urls")),
    path("auth/", include("modules.identity.interfaces.api.urls")),
    path("tenants/", include("modules.tenancy.interfaces.api.urls")),
    path("tenants/", include("modules.audit.interfaces.api.urls")),
]
if settings.API_DOCS_ENABLED:
    api_patterns += [
        path("schema/", SpectacularAPIView.as_view(), name="schema"),
        path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    ]

urlpatterns = [
    path("health/ready/", readiness, name="health-ready"),
    path("health/live/", liveness, name="health-live"),
    path("api/v1/", include(api_patterns)),
]
