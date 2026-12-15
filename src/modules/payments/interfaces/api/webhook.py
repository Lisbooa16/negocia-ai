"""No provider has been selected: there is deliberately no permissive verifier."""

from django.http import JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


@csrf_exempt
@require_POST
def unavailable_webhook(request, provider):
    # Bound original bytes before any parsing. No arbitrary tenant is resolved.
    body = request.read(65537)
    status, code = (
        (413, "request_too_large") if len(body) > 65536 else (503, "webhook_provider_unavailable")
    )
    response = JsonResponse({"code": code}, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


urlpatterns = [path("webhooks/<slug:provider>/", unavailable_webhook, name="payment-webhook")]
