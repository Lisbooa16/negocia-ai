from decimal import Decimal
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import connections, transaction

from modules.negotiation.application.counteroffers import GenerateCounterCommand
from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("sample", range(3))
def test_counter_transaction_benchmark(world, settings, monkeypatch, sample):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-benchmark-idempotency-key-001"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer, outstanding_amount=Decimal("5000"))
    published_policy(row, discount_initial_pct=Decimal("60"))
    actor = context(tenant, customer)
    session = DjangoSessionRepository().start(actor, row.id, uuid4()).session
    repo = DjangoOfferRepository(TestAgreementLookup())
    initial = repo.initial(actor, GenerateInitialCommand(session.id, 1, uuid4()))
    command = GenerateCounterCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        uuid4(),
        CounterBudget(Decimal("200"), Decimal("0")),
    )
    held, compute, unlocked = [], [], []
    acquired = None
    db = connections["default"]
    original_commit = db.commit
    from modules.negotiation.infrastructure import offers

    calculate = offers.counteroffer

    def observe(execute, sql, params, many, context):
        nonlocal acquired
        result = execute(sql, params, many, context)
        if acquired is None and 'FROM "tenancy_tenant"' in sql and "FOR UPDATE" in sql:
            acquired = perf_counter()
        return result

    def commit():
        nonlocal acquired
        original_commit()
        if acquired is not None:
            held.append(perf_counter() - acquired)
            acquired = None

    def measured(*args, **kwargs):
        unlocked.append(transaction.get_autocommit())
        start = perf_counter()
        result = calculate(*args, **kwargs)
        compute.append(perf_counter() - start)
        assert result.discounts_checked == 5201
        assert result.pairs_checked == 57211
        return result

    monkeypatch.setattr(offers, "counteroffer", measured)
    start = perf_counter()
    with db.execute_wrapper(observe), patch.object(db, "commit", commit):
        result = repo.counter(actor, command)
    elapsed = perf_counter() - start
    assert result["status"] == "CURRENT"
    print(
        f"BENCH total={elapsed:.6f}s compute={sum(compute):.6f}s held={sum(held):.6f}s max_held={max(held):.6f}s transactions={len(held)} unlocked={all(unlocked)}"
    )
