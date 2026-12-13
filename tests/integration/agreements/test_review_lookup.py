import json
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.agreements.domain.consent import AcceptOfferCommand
from modules.agreements.domain.lifecycle import BLOCKING, AgreementStatus
from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.agreements.infrastructure.lookup import DjangoActiveAgreementLookup
from modules.negotiation.application.eligibility import AgreementState
from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.agreements.test_formalization import setup
from tests.integration.agreements.test_lifecycle import SyntheticPaymentAuthority

pytestmark = pytest.mark.django_db(transaction=True)


def next_offer(repo, actor, debt):
    session = DjangoSessionRepository().start(actor, debt.id, uuid4()).session
    offer = DjangoOfferRepository().initial(actor, GenerateInitialCommand(session.id, 1, uuid4()))
    revision, option = UUID(offer["id"]), UUID(offer["options"][0]["id"])
    terms = repo.terms(actor, session.id, revision, option)
    return AcceptOfferCommand(
        session.id,
        offer["session_version"],
        revision,
        option,
        1,
        terms["terms_hash"],
        True,
        uuid4(),
    )


@pytest.mark.parametrize("invalid", ["UNKNOWN", None])
def test_lookup_detects_invalid_persisted_state_without_repair(world, invalid):
    repo, actor, cmd, debt, *_ = setup(world)
    repo.accept(actor, cmd)
    lookup = DjangoActiveAgreementLookup()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE agreements_agreement DISABLE TRIGGER USER")
            cursor.execute("ALTER TABLE agreements_agreement DROP CONSTRAINT agr_status")
            cursor.execute("ALTER TABLE agreements_agreement ALTER COLUMN status DROP NOT NULL")
        Agreement.objects.update(status=invalid)
        assert lookup.lookup(debt.tenant_id, debt.id) is AgreementState.UNAVAILABLE
        transaction.set_rollback(True)
    assert Agreement.objects.get().status == "PENDING_PAYMENT"


def test_lookup_detects_duplicates_even_if_uniqueness_was_bypassed(world):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    DjangoAgreementLifecycle(SyntheticPaymentAuthority()).transition(
        debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4()
    )
    repo.accept(actor, next_offer(repo, actor, debt))
    lookup = DjangoActiveAgreementLookup()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE agreements_agreement DISABLE TRIGGER USER")
            cursor.execute("DROP INDEX agr_one_blocking_debt")
        Agreement.objects.filter(id=aid).update(status="PENDING_PAYMENT")
        assert lookup.lookup(debt.tenant_id, debt.id) is AgreementState.UNAVAILABLE
        transaction.set_rollback(True)
    with transaction.atomic():
        assert lookup.lookup(debt.tenant_id, debt.id) is AgreementState.ACTIVE


def test_lookup_aggregate_with_growing_real_history_and_tenant_scope(world):
    repo, actor, cmd, debt, *_ = setup(world)
    lookup = DjangoActiveAgreementLookup()
    service = DjangoAgreementLifecycle(SyntheticPaymentAuthority())
    observations = []
    for history_size in range(1, 25):
        if history_size > 1:
            cmd = next_offer(repo, actor, debt)
        aid = UUID(repo.accept(actor, cmd)["id"])
        service.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4())
        if history_size not in {1, 12, 24}:
            continue
        with transaction.atomic():
            started = perf_counter()
            with CaptureQueriesContext(connection) as legacy_queries:
                statuses = list(
                    Agreement.objects.filter(tenant_id=debt.tenant_id, debt_id=debt.id).values_list(
                        "status", flat=True
                    )
                )
            legacy_seconds = perf_counter() - started
            assert len(statuses) == history_size and not any(s in BLOCKING for s in statuses)
            started = perf_counter()
            with CaptureQueriesContext(connection) as queries:
                result = lookup.lookup(debt.tenant_id, debt.id)
            elapsed = perf_counter() - started
            assert result is AgreementState.NONE
            selects = [q["sql"] for q in queries if q["sql"].lstrip().startswith("SELECT")]
            assert len(selects) == 1 and selects[0].count("COUNT(") == 2
            with connection.cursor() as cursor:
                cursor.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + selects[0])
                plan = cursor.fetchone()[0]
            observations.append(
                {
                    "history_size": history_size,
                    "legacy_rows_returned": len(statuses),
                    "aggregate_rows_returned": 1,
                    "legacy_queries": len(legacy_queries),
                    "queries_with_savepoint": len(queries),
                    "legacy_seconds": legacy_seconds,
                    "aggregate_seconds": elapsed,
                    "plan": plan,
                }
            )
    active = repo.accept(actor, next_offer(repo, actor, debt))
    with transaction.atomic():
        assert lookup.lookup(debt.tenant_id, debt.id) is AgreementState.ACTIVE
        assert lookup.lookup(world[1].id, debt.id) is AgreementState.NONE
        assert lookup.lookup(debt.tenant_id, uuid4()) is AgreementState.NONE
    assert active["status"] == "PENDING_PAYMENT"
    directory = Path(".git/neg7-review")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "lookup-benchmark.json").write_text(
        json.dumps(observations, indent=2), encoding="utf-8"
    )
