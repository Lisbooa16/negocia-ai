from django.http import JsonResponse
from django.urls import include, path
from django.conf import settings
from django.views.decorators.http import require_GET
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


from .health import liveness, readiness


api_patterns = []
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
