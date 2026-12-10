from collections import deque
from time import perf_counter
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.debts.infrastructure.django.models import Debt, DebtBalanceVersion

from .portfolio_helpers import create as portfolio
from .portfolio_helpers import creditor
from .test_csv_import_api import HEADER
from .test_csv_import_concurrency import prepare

pytestmark = pytest.mark.django_db


def synthetic_cpf(number):
    digits = f"{number:09d}"
    for length in (9, 10):
        digit = (sum(int(digits[i]) * (length + 1 - i) for i in range(length)) * 10) % 11
        digits += str(0 if digit == 10 else digit)
    return digits


@pytest.mark.parametrize("count", [100, 1000])
def test_representative_batch_cost(world, count):
    a, _, users = world
    grouping = portfolio(a, creditor(a))
    text = HEADER + "".join(
        f"{synthetic_cpf(i)},Consumidor Sintetico {i},contract-{i},debt-{i},5000.00,5500.00,2026-08-10\n"
        for i in range(1, count + 1)
    )
    operation = prepare(a, users["ma"], grouping, text=text)
    with (
        patch.object(connection, "queries_log", deque(maxlen=50000)),
        CaptureQueriesContext(connection) as queries,
    ):
        start = perf_counter()
        result = operation()
        duration = perf_counter() - start
        query_count = len(queries)
    print(f"IMPORT_BENCH rows={count} queries={query_count} seconds={duration:.3f}")
    assert result.batch.debts_created == count
    assert Debt.objects.count() == DebtBalanceVersion.objects.count() == count
