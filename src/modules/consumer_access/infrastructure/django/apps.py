from django.apps import AppConfig
from django.core.exceptions import ImproperlyConfigured


class ConsumerAccessConfig(AppConfig):
    name = "modules.consumer_access.infrastructure.django"
    label = "consumer_access"

    def ready(self):
        from django.conf import settings

        # No approved provider integration exists. A flag alone cannot open public access.
        if settings.CONSUMER_ACCESS_ENABLED:
            raise ImproperlyConfigured(
                "Consumer access requires approved real identity and delivery integrations."
            )
