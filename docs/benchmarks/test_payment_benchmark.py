"""Opt-in synthetic PostgreSQL benchmark: uv run pytest docs/benchmarks -q -s."""

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.payments.domain.contracts import Capabilities
from modules.payments.infrastructure.charges import DjangoCharges
from modules.payments.infrastructure.django.models import (
    FinancialAccount,
    FinancialConfiguration,
    PaymentCharge,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.agreements.test_formalization import setup
from tests.integration.consumer_access.conftest import world
from tests.integration.payments.test_flow import (
    ApprovedTestPolicy,
    NetworkBoundaryGateway,
    event_for,
)

__all__ = ["world"]
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "mode,count,down",
    [
        ("CASH", 1, "0"),
        ("INSTALLMENTS", 12, "0"),
        ("INSTALLMENTS", 24, "0"),
        ("INSTALLMENTS", 12, "10"),
    ],
)
def test_payment_benchmark(world, mode, count, down):
    repository, actor, command, debt, *_ = setup(
        world,
        mode=mode,
        amount="5000",
        max_installments=max(count, 1),
        min_down_payment_pct=Decimal(down),
    )
    aid = UUID(repository.accept(actor, command)["id"])
    receipt = repository.get(actor, aid, receipt=True)
    FinancialAccount.objects.create(
        tenant_id=debt.tenant_id,
        creditor_id=debt.creditor_id,
        provider="synthetic",
        account="benchmark",
    )
    config = FinancialConfiguration.objects.create(
        tenant_id=debt.tenant_id,
        creditor_id=debt.creditor_id,
        version=1,
        provider="synthetic",
        account="benchmark",
        capabilities=asdict(Capabilities(*([True] * 8))),
        operational=True,
        credential_reference="env:BENCHMARK_KEY",
        webhook_secret_reference="env:BENCHMARK_WEBHOOK",
        expiration_seconds=600,
        created_at=timezone.now(),
    )
    external_ms = []

    class Gateway(NetworkBoundaryGateway):
        def create_charge(self, command):
            start = perf_counter()
            result = super().create_charge(command)
            external_ms.append((perf_counter() - start) * 1000)
            return result

    charges = DjangoCharges(Gateway(), ApprovedTestPolicy())
    inbox = DjangoPaymentInbox()
    lock_start, lock_ms = None, []
    original_commit = connection.commit

    def execute(execute, sql, params, many, context):
        nonlocal lock_start
        result = execute(sql, params, many, context)
        if "FOR UPDATE" in sql and lock_start is None:
            lock_start = perf_counter()
        return result

    def commit():
        nonlocal lock_start
        original_commit()
        if lock_start is not None:
            lock_ms.append((perf_counter() - lock_start) * 1000)
            lock_start = None

    timings = []
    with (
        CaptureQueriesContext(connection) as captured,
        connection.execute_wrapper(execute),
        patch.object(connection, "commit", commit),
    ):
        for installment in Installment.objects.filter(agreement_id=aid).order_by("sequence"):
            start = perf_counter()
            response = charges.create(actor, aid, installment.id, uuid4())
            charge = PaymentCharge.objects.get(id=response["id"])
            eid = inbox.receive(event_for(charge, config))
            inbox.process(eid)
            timings.append((perf_counter() - start) * 1000)
        start = perf_counter()
        assert inbox.process(eid) == "DONE"
        replay_ms = (perf_counter() - start) * 1000
    assert Agreement.objects.get(id=aid).status == "SETTLED"
    assert repository.get(actor, aid, receipt=True) == receipt
    output = {
        "mode": mode,
        "configured_installments": count,
        "down_pct": down,
        "obligations": len(timings),
        "queries": len(captured),
        "payment_pipeline_ms": timings,
        "first_lock_to_commit_ms": lock_ms,
        "synthetic_provider_ms": external_ms,
        "processed_inbox_replay_ms": replay_ms,
        "materialized_contractual_rows_max": count + (down != "0"),
    }
    destination = Path(".git/neg8")
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"benchmark-{mode}-{count}-{down}.json").write_text(
        json.dumps(output), encoding="utf-8"
    )
    print(json.dumps(output))


@pytest.mark.parametrize("winner", ["payment", "scheduler"])
def test_webhook_scheduler_lock_orders(world, winner):
    from datetime import timedelta

    from modules.payments.infrastructure.django.models import InstallmentPaymentState
    from modules.payments.infrastructure.overdue import DjangoOverdue
    from tests.integration.payments.test_flow import arrange
    from tests.integration.payments.test_payment_overdue import after_due, approve
    from tests.integration.payments.test_payment_races import racing_commit

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    approve(config, aid)
    now = after_due(installment)
    worker = DjangoOverdue(lambda: now)
    inbox = DjangoPaymentInbox(lambda: now + timedelta(seconds=1))
    eid = inbox.receive(event_for(PaymentCharge.objects.get(), config))
    sid = InstallmentPaymentState.objects.get().id
    first, second = racing_commit(
        (lambda: inbox.process(eid)) if winner == "payment" else (lambda: worker.process(sid)),
        (lambda: worker.process(sid)) if winner == "payment" else (lambda: inbox.process(eid)),
    )
    assert (first, second) == (
        ("DONE", "INELIGIBLE") if winner == "payment" else ("RECONCILIATION_REQUIRED", "DONE")
    )
    assert InstallmentPaymentState.objects.get().status == "PAID"
    assert Agreement.objects.get().status == "SETTLED"


@pytest.mark.parametrize("winner", ["settlement", "session"])
def test_settlement_new_negotiation_lock_orders(world, winner):
    from modules.negotiation.application.eligibility import EligibilityReason
    from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository
    from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
    from tests.integration.negotiation.test_ordered_races import attempt
    from tests.integration.payments.test_flow import arrange
    from tests.integration.payments.test_payment_races import racing_commit

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event_for(charge, config))
    sessions = DjangoSessionRepository()
    first, second = racing_commit(
        (lambda: inbox.process(eid))
        if winner == "settlement"
        else (lambda: sessions.start(actor, charge.debt_id, uuid4())),
        (lambda: attempt(lambda: sessions.start(actor, charge.debt_id, uuid4())))
        if winner == "settlement"
        else (lambda: inbox.process(eid)),
    )
    if winner == "settlement":
        assert first == "DONE" and second == "financial_settlement_pending"
    else:
        assert second == "DONE"
        decision = DjangoEligibilityRepository().evaluate(
            actor, first.session.id, first.session.version
        )
        assert decision.reason is EligibilityReason.FINANCIAL_SETTLEMENT_PENDING
    assert Agreement.objects.get(id=aid).status == "SETTLED"


def test_payment_schema_upgrade_reapply_preserves_legacy_agreement(world):
    from django.db.migrations.executor import MigrationExecutor

    from modules.agreements.infrastructure.django.models import OutboxEvent
    from modules.payments.infrastructure.django.models import (
        InstallmentPaymentState,
        PaymentTransaction,
    )
    from modules.payments.infrastructure.outbox import DjangoPaymentOutbox

    repository, actor, command, *_ = setup(world, mode="CASH")
    aid = UUID(repository.accept(actor, command)["id"])
    receipt = repository.get(actor, aid, receipt=True)
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate([("payments", "0001_initial")])
    assert repository.get(actor, aid, receipt=True) == receipt
    executor = MigrationExecutor(connection)
    executor.migrate(latest)
    assert repository.get(actor, aid, receipt=True) == receipt
    assert not PaymentTransaction.objects.exists() and not InstallmentPaymentState.objects.exists()
    outbox = DjangoPaymentOutbox()
    assert outbox.consume_agreement_created(OutboxEvent.objects.get(aggregate_id=aid).id)
    assert InstallmentPaymentState.objects.get().status == "PENDING"


def test_schema_reverse_guard_preserves_payment_evidence(world):
    from importlib import import_module

    from django.apps import apps
    from django.db.migrations.exceptions import IrreversibleError

    from modules.payments.infrastructure.django.models import PaymentAllocation, PaymentTransaction
    from tests.integration.payments.test_flow import arrange

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    before = list(PaymentTransaction.objects.values())
    guard = import_module(
        "modules.payments.infrastructure.django.migrations.0002_financial_integrity"
    )
    with pytest.raises(IrreversibleError):
        guard.reverse(apps, connection.schema_editor())
    assert list(PaymentTransaction.objects.values()) == before
    assert (
        PaymentAllocation.objects.count() == 1 and Agreement.objects.get(id=aid).status == "SETTLED"
    )


def test_payment_outbox_failure_rolls_back_fact_but_retains_inbox(world, monkeypatch):
    from django.db import DatabaseError

    from modules.payments.infrastructure.django.models import (
        InstallmentPaymentState,
        PaymentAllocation,
        PaymentOutbox,
        PaymentTransaction,
        PaymentWebhookEvent,
    )
    from tests.integration.payments.test_flow import arrange

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event_for(PaymentCharge.objects.get(), config))

    def fail(*args, **kwargs):
        raise DatabaseError("synthetic outbox outage")

    with monkeypatch.context() as patcher:
        patcher.setattr(PaymentOutbox.objects, "create", fail)
        with pytest.raises(DatabaseError):
            inbox.process(eid)
    assert not PaymentTransaction.objects.exists() and not PaymentAllocation.objects.exists()
    assert InstallmentPaymentState.objects.get().status == "PENDING"
    assert PaymentWebhookEvent.objects.get(id=eid).status == "PENDING"
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert inbox.process(eid) == "DONE"
    assert Agreement.objects.get(id=aid).status == "SETTLED"


def test_overdue_uses_commercial_midnight_boundary(world, settings):
    from datetime import UTC, datetime, time, timedelta
    from zoneinfo import ZoneInfo

    from modules.payments.infrastructure.django.models import InstallmentPaymentState
    from modules.payments.infrastructure.overdue import DjangoOverdue
    from tests.integration.payments.test_flow import arrange
    from tests.integration.payments.test_payment_overdue import approve, initialize_states

    _, actor, aid, installment, config, _, _ = arrange(world)
    initialize_states(actor, aid)
    approve(config, aid)
    boundary = datetime.combine(
        installment.due_date + timedelta(days=1), time(0), ZoneInfo(settings.BUSINESS_TIME_ZONE)
    ).astimezone(UTC)
    sid = InstallmentPaymentState.objects.get().id
    assert DjangoOverdue(lambda: boundary - timedelta(microseconds=1)).process(sid) == "NOT_DUE"
    assert InstallmentPaymentState.objects.get().status == "PENDING"
    assert DjangoOverdue(lambda: boundary).process(sid) == "OVERDUE"
    installment.refresh_from_db()
    assert (
        installment.due_date
        == (boundary - timedelta(microseconds=1))
        .astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE))
        .date()
    )
