"""CLI control of the isolated synthetic browser DB; never an HTTP/product API."""

import json
import os
import sys
from pathlib import Path
from uuid import UUID

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "src")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
os.environ["TEST_DATABASE_URL"] = "postgresql://neg9:neg9-test-only@127.0.0.1:55459/neg9_browser"
os.environ["TEST_REDIS_URL"] = "redis://127.0.0.1:56459/13"
os.environ["DATABASE_STATEMENT_TIMEOUT_MS"] = "30000"

import django  # noqa: E402

django.setup()

from modules.payments.infrastructure.django.models import FinancialConfiguration, PaymentCharge  # noqa: E402
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox  # noqa: E402
from tests.e2e_fixtures import build  # noqa: E402
from tests.integration.payments.test_flow import event_for  # noqa: E402

if sys.argv[1] == "fixture":
    (root / "frontend" / ".e2e-clock.json").write_text('{"seconds":0}', encoding="utf-8")
    print(json.dumps(build(sys.argv[2] if len(sys.argv) > 2 else "success")))
elif sys.argv[1] == "advance":
    seconds = int(sys.argv[2])
    assert 0 <= seconds <= 172800
    (root / "frontend" / ".e2e-clock.json").write_text(
        json.dumps({"seconds": seconds}), encoding="utf-8"
    )
    print(json.dumps({"advanced": True}))
elif sys.argv[1] == "confirm":
    charges = PaymentCharge.objects.filter(agreement_id=UUID(sys.argv[2]))
    if len(sys.argv) > 3:
        charges = charges.filter(id=UUID(sys.argv[3]))
    charge = charges.get()
    config = FinancialConfiguration.objects.get(id=charge.configuration_id)
    inbox = DjangoPaymentInbox()
    assert inbox.process(inbox.receive(event_for(charge, config))) == "DONE"
    print(json.dumps({"confirmed": True}))
else:
    raise ValueError("Unsupported synthetic test command")
