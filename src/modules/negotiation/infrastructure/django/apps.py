from django.apps import AppConfig
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class NegotiationConfig(AppConfig):
    name = "modules.negotiation.infrastructure.django"
    label = "negotiation"

    def ready(self):
        if (
            type(settings.NEGOTIATION_TTL_SECONDS) is not int
            or not 1 <= settings.NEGOTIATION_TTL_SECONDS <= 31536000
        ):
            raise ImproperlyConfigured("NEGOTIATION_TTL_SECONDS must be between 1 and 31536000")
