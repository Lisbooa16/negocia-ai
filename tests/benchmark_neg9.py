"""Small reproducible read-model benchmark; only the dedicated synthetic browser DB."""

import json
import os
import sys
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "src")]
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
os.environ["TEST_DATABASE_URL"] = "postgresql://neg9:neg9-test-only@127.0.0.1:55459/neg9_browser"
os.environ["TEST_REDIS_URL"] = "redis://127.0.0.1:56459/13"
os.environ["DATABASE_STATEMENT_TIMEOUT_MS"] = "30000"

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion  # noqa: E402
from modules.identity.infrastructure.django.models import Membership, User  # noqa: E402
from tests.integration.consumer_access.conftest import debt, world  # noqa: E402

tenant, _, customer, *_ = world.__wrapped__()
base = debt(tenant, customer)
user = User.objects.create_user(uuid4().hex)
Membership.objects.create(user=user, tenant_id=tenant.id, role="MANAGER")
client = APIClient()
client.force_login(user)
today = timezone.localdate().isoformat()
url = f"/api/v1/tenants/{tenant.id}/dashboard/recovery/?date_from={today}&date_to={today}"
results = []
for size in (1, 100, 1000):
    existing = Debt.objects.filter(tenant=tenant).count()
    rows = [
        Debt(
            id=uuid4(),
            tenant=tenant,
            creditor_id=base.creditor_id,
            contract_id=base.contract_id,
            portfolio_id=base.portfolio_id,
            external_reference=f"benchmark-{i}",
            original_amount=base.original_amount,
            outstanding_amount=base.outstanding_amount,
            currency="BRL",
            due_date=base.due_date,
            status="OPEN",
            balance_version=1,
            created_at=timezone.now(),
            updated_at=timezone.now(),
        )
        for i in range(existing, size)
    ]
    Debt.objects.bulk_create(rows)
    DebtBalanceVersion.objects.bulk_create(
        [
            DebtBalanceVersion(
                id=uuid4(),
                tenant=tenant,
                debt=row,
                version=1,
                outstanding_amount=row.outstanding_amount,
                currency="BRL",
                status="OPEN",
                occurred_at=row.created_at,
                source="INITIAL_REGISTRATION",
            )
            for row in rows
        ]
    )
    times, queries = [], []
    for _ in range(3):
        with CaptureQueriesContext(connection) as captured:
            started = perf_counter()
            response = client.get(url)
            times.append((perf_counter() - started) * 1000)
        assert response.status_code == 200, response.content
        queries.append(len(captured))
    results.append(
        {
            "debts": size,
            "agreements": 0,
            "median_ms": round(median(times), 3),
            "sql_queries_min": min(queries),
            "sql_queries_max": max(queries),
            "response_bytes": len(response.content),
        }
    )
print(
    json.dumps(
        {
            "scope": "synthetic debts; empty agreement/payment history",
            "samples_per_size": 3,
            "results": results,
        },
        indent=2,
    )
)
