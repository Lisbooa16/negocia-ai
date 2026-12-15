from dataclasses import replace
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, AgreementEvent, Installment
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.payments.domain.contracts import EventKind
from modules.payments.infrastructure.consolidation import DjangoPaymentConsolidation
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentConsolidationWork,
    PaymentEvent,
    PaymentTransaction,
    SettlementHold,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from modules.tenancy.infrastructure.django.models import Tenant
from tests.integration.payments.test_flow import arrange, event_for
from tests.integration.payments.test_payment_overdue import after_due, approve

pytestmark = pytest.mark.django_db(transaction=True)


def blocked_settlement(world, kind=EventKind.EXPIRED):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    event = event_for(charge, config)
    inbox = DjangoPaymentInbox()
    pending = inbox.receive(replace(event, kind=kind, external_event_id=str(uuid4())))
    inbox.process(inbox.receive(event))
    work = PaymentConsolidationWork.objects.get(agreement_id=aid)
    assert work.status == "PENDING" and work.failure_code == "financial_review_required"
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert InstallmentPaymentState.objects.get().status == "PAID"
    assert PaymentAllocation.objects.count() == PaymentTransaction.objects.count() == 1
    assert not SettlementHold.objects.exists()
    return aid, inbox, pending, work


@pytest.mark.parametrize("kind", [EventKind.PENDING, EventKind.EXPIRED, EventKind.CANCELLED])
def test_finishing_nonfinancial_receipt_durably_recovers_settlement(world, kind):
    aid, inbox, pending, work = blocked_settlement(world, kind)
    service = DjangoPaymentConsolidation()
    assert service.recover(work.id) == "PENDING"
    assert inbox.process(pending) == "DONE"
    work.refresh_from_db()
    assert work.status == "PENDING" and work.next_attempt_at <= timezone.now()
    # Receipt closure and work are durable before the separate worker runs.
    assert not SettlementHold.objects.exists()
    call_command("recover_payments", "consolidations", limit=1, stdout=StringIO())
    agreement = Agreement.objects.get(id=aid)
    assert agreement.status == "SETTLED" and agreement.version == 2
    hold = SettlementHold.objects.get(agreement_id=aid)
    assert hold.evidence_id == PaymentAllocation.objects.get().id
    assert hold.balance_version == agreement.balance_version
    assert work.id == PaymentConsolidationWork.objects.get(agreement_id=aid).id
    assert inbox.process(pending) == "DONE"
    assert service.recover(work.id) == "DONE"
    assert AgreementEvent.objects.filter(state_after="SETTLED").count() == 1
    assert PaymentEvent.objects.filter(event_type="AgreementSettled").count() == 1
    assert SettlementHold.objects.count() == PaymentTransaction.objects.count() == 1


def test_worker_audit_failure_rolls_back_transition_hold_and_completion(world, monkeypatch):
    aid, inbox, pending, work = blocked_settlement(world)
    inbox.process(pending)

    def fail(*args):
        raise AuditUnavailableError()

    service = DjangoPaymentConsolidation()
    with monkeypatch.context() as patch:
        patch.setattr("modules.payments.infrastructure.consolidation.audit", fail)
        with pytest.raises(AuditUnavailableError):
            service.recover(work.id)
    work.refresh_from_db()
    assert work.status == "PENDING"
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert not SettlementHold.objects.exists()
    assert not AgreementEvent.objects.filter(state_after="SETTLED").exists()
    assert PaymentAllocation.objects.count() == PaymentTransaction.objects.count() == 1
    assert service.recover(work.id) == "DONE"
    assert Agreement.objects.get(id=aid).status == "SETTLED"


def test_still_pending_receipt_or_suspended_tenant_does_not_authorize_settlement(world):
    aid, inbox, pending, work = blocked_settlement(world)
    future = timezone.now() + timedelta(minutes=2)
    assert DjangoPaymentConsolidation(lambda: future).recover(work.id) == "PENDING"
    inbox.process(pending)
    Tenant.objects.filter(id=work.tenant_id).update(status="SUSPENDED")
    assert DjangoPaymentConsolidation().recover(work.id) == "PENDING"
    work.refresh_from_db()
    assert work.failure_code == "tenant_suspended"
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert not SettlementHold.objects.exists()


def test_deferred_worker_preserves_prior_reversal_blocker(world):
    aid, inbox, pending, work = blocked_settlement(world)
    inbox.process(pending)
    charge = PaymentCharge.objects.get()
    from modules.payments.infrastructure.django.models import FinancialConfiguration

    reversal = replace(
        event_for(charge, FinancialConfiguration.objects.get()), kind=EventKind.REVERSED
    )
    inbox.process(inbox.receive(reversal))
    assert DjangoPaymentConsolidation().recover(work.id) == "PENDING"
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert not SettlementHold.objects.exists()


def test_re_evaluation_reuses_evidence_without_reusing_transition_command_key(world):
    _, actor, aid, installment, config, _, charges = arrange(world, mode="INSTALLMENTS")
    approve(config, aid)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert Agreement.objects.get(id=aid).status == "ACTIVE"
    next_installment = Installment.objects.filter(agreement_id=aid).order_by("sequence")[1]
    now = after_due(next_installment)
    service = DjangoPaymentConsolidation(lambda: now)
    # A relevant event or an approved local producer can requeue the same durable work.
    with transaction.atomic():
        Tenant.objects.select_for_update().get(id=config.tenant_id)
        from modules.payments.infrastructure.charges import locked_agreement

        service.request_locked(locked_agreement(config.tenant_id, aid))
    assert service.recover(PaymentConsolidationWork.objects.get().id) == "DONE"
    assert Agreement.objects.get(id=aid).status == "OVERDUE"
    assert PaymentAllocation.objects.count() == 1


@pytest.mark.parametrize("field", ["tenant_id", "agreement_id"])
def test_work_scope_cannot_be_reassigned(world, field):
    _, _, _, work = blocked_settlement(world)
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentConsolidationWork.objects.filter(id=work.id).update(**{field: uuid4()})


def test_migration_backfills_already_paid_unconsolidated_agreement(world, monkeypatch):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    with monkeypatch.context() as patch:
        patch.setattr(DjangoPaymentConsolidation, "request_locked", lambda *args: None)
        patch.setattr(DjangoPaymentConsolidation, "apply_locked", lambda *args: "PENDING")
        inbox = DjangoPaymentInbox()
        inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert not PaymentConsolidationWork.objects.exists()
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    previous = [("payments", "0015_paymentqueryrecovery_paymentqueryresume")]
    latest = [("payments", "0016_paymentconsolidationwork")]
    try:
        MigrationExecutor(connection).migrate(previous)
        MigrationExecutor(connection).migrate(latest)
        work = PaymentConsolidationWork.objects.get(agreement_id=aid)
        assert work.status == "PENDING"
        assert DjangoPaymentConsolidation().recover(work.id) == "DONE"
        assert Agreement.objects.get(id=aid).status == "SETTLED"
    finally:
        MigrationExecutor(connection).migrate(latest)
