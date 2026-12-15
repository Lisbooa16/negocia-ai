"""Local-only synthetic browser fixture. Never copied into the runtime image.

Requires a separately created neg9_e2e PostgreSQL database. The regular AppConfig
startup gate runs first; synthetic authorities are installed only afterwards.
"""

import json
import os
import sys
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
os.environ["TEST_DATABASE_URL"] = "postgresql://neg9:neg9-test-only@127.0.0.1:55459/neg9_browser"
os.environ["TEST_REDIS_URL"] = "redis://127.0.0.1:56459/13"
os.environ["DATABASE_STATEMENT_TIMEOUT_MS"] = "30000"

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from modules.agreements.infrastructure.repository import DjangoAgreementRepository  # noqa: E402
from modules.agreements.interfaces.api import views as agreement_views  # noqa: E402
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import initialize_key  # noqa: E402
from modules.identity.infrastructure.django.models import Membership, User  # noqa: E402
from modules.negotiation.infrastructure import offers as offer_module  # noqa: E402
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository  # noqa: E402
from modules.negotiation.interfaces.api import views as negotiation_views  # noqa: E402
from modules.payments.infrastructure.charges import DjangoCharges  # noqa: E402
from modules.payments.interfaces.api import views as payment_views  # noqa: E402
from tests.e2e_fixtures import build  # noqa: E402
from tests.integration.payments.test_flow import ApprovedTestPolicy  # noqa: E402
from tests.unit.payments.fake import FakePaymentGateway  # noqa: E402

settings.CONSUMER_ACCESS_ENABLED = True
settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
settings.CONSUMER_COOKIE_SECURE = False
settings.CONSUMER_RATE_HMAC_KEY = uuid4().hex + uuid4().hex
settings.LOGIN_RATE_HMAC_KEY = uuid4().hex
settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-browser-negotiation-key-000001"
settings.CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:5173", "http://127.0.0.1:5174"]
call_command("migrate", verbosity=0, interactive=False)
initialize_key()
clock_file = ROOT / "frontend" / ".e2e-clock.json"
clock_file.write_text('{"seconds":0}', encoding="utf-8")


def browser_clock():
    return timezone.now() + timedelta(
        seconds=json.loads(clock_file.read_text(encoding="utf-8"))["seconds"]
    )


class BrowserOfferRepository(offer_module.DjangoOfferRepository):
    def __init__(self, agreements=None, clock=None):
        super().__init__(agreements, clock or browser_clock)


offer_module.DjangoOfferRepository = BrowserOfferRepository
agreement_views.DjangoAgreementRepository = lambda: DjangoAgreementRepository(clock=browser_clock)
negotiation_views.DjangoSessionRepository = lambda: DjangoSessionRepository(clock=browser_clock)


class BrowserGateway(FakePaymentGateway):
    def create_charge(self, command):
        self.mode = (
            "timeout_after" if command.configuration.account.startswith("unknown-") else "success"
        )
        return super().create_charge(command)


gateway = BrowserGateway()
payment_views.DjangoCharges = lambda: DjangoCharges(gateway, ApprovedTestPolicy())
fixture = ROOT / "frontend" / ".e2e-fixture.json"
data = build()
user, _ = User.objects.get_or_create(username="browser-manager")
user.set_password("synthetic-browser-only")
user.save()
Membership.objects.create(user=user, tenant_id=data["tenant_id"], role="MANAGER")
fixture.write_text(
    json.dumps(data),
    encoding="utf-8",
)
call_command("runserver", "127.0.0.1:8001", use_reloader=False)
