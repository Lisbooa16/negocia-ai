import json
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from uuid import UUID

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.agreements.infrastructure.repository import DjangoActiveAgreementLookup
from tests.integration.agreements.test_formalization import setup

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "mode,count,entry",
    [
        ("CASH", 12, "0"),
        ("INSTALLMENTS", 12, "0"),
        ("INSTALLMENTS", 12, "10"),
        ("INSTALLMENTS", 24, "0"),
    ],
)
def test_schedule_and_local_measurements(world, mode, count, entry):
    repo, actor, cmd, debt, presented, *_ = setup(
        world,
        mode=mode,
        amount="5000",
        max_installments=count,
        min_down_payment_pct=Decimal(entry),
        discount_initial_pct=Decimal("52"),
    )
    observations = {}

    def measure(name, operation):
        start = perf_counter()
        with CaptureQueriesContext(connection) as queries:
            result = operation()
        observations[name] = {"queries": len(queries), "seconds": perf_counter() - start}
        return result

    locked_at = None
    lock_windows = []
    original_commit = connection.commit

    def observer(execute, sql, params, many, context):
        nonlocal locked_at
        result = execute(sql, params, many, context)
        if '"tenancy_tenant"' in sql and "FOR UPDATE" in sql and locked_at is None:
            locked_at = perf_counter()
        return result

    def commit():
        original_commit()
        if locked_at is not None:
            lock_windows.append(perf_counter() - locked_at)

    from unittest.mock import patch

    with connection.execute_wrapper(observer), patch.object(connection, "commit", commit):
        result = measure("accept", lambda: repo.accept(actor, cmd))
    aid = UUID(result["id"])
    measure("read", lambda: repo.get(actor, aid))
    measure("receipt", lambda: repo.get(actor, aid, receipt=True))
    measure("replay", lambda: repo.accept(actor, cmd))
    with transaction.atomic():
        measure("gate", lambda: DjangoActiveAgreementLookup().lookup(debt.tenant_id, debt.id))
    assert result["receipt"]["terms"] == presented["terms"]
    payments = list(Installment.objects.order_by("sequence"))
    assert sum(p.amount for p in payments) == Decimal("2400")
    if mode == "CASH":
        assert len(payments) == 1 and payments[0].amount == Decimal("2400")
    elif entry == "0":
        assert len(payments) == count
        assert all(p.amount == Decimal("2400") / count for p in payments)
    else:
        assert len(payments) == count + 1 and payments[0].payment_kind == "DOWN_PAYMENT"
    assert Agreement.objects.get().payable_total == 2400
    evidence = Path(".git/neg7-evidence")
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / f"benchmark-{mode}-{count}-{entry}.json").write_text(
        json.dumps(
            {
                "case": {"mode": mode, "count": count, "entry_pct": entry},
                "operations": observations,
                "tenant_lock_to_commit_seconds": lock_windows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
