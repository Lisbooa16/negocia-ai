from dataclasses import replace
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.payments.domain.contracts import EventKind, PaymentError
from modules.payments.infrastructure.charges import eligible
from modules.payments.infrastructure.django.models import (
    FinancialAccount,
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentOutbox,
    PaymentQueryRecovery,
    PaymentQueryResume,
    PaymentReconciliation,
    PaymentTransaction,
    PaymentWebhookEvent,
    SettlementHold,
)
from modules.payments.infrastructure.integrity import pending_receipts
from modules.payments.infrastructure.overdue import DjangoOverdue, consolidated
from modules.payments.infrastructure.query_recovery import resume_query
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from modules.tenancy.infrastructure.django.models import Creditor
from tests.integration.payments.test_flow import arrange, event_for
from tests.integration.payments.test_payment_overdue import after_due, approve, initialize_states

pytestmark = pytest.mark.django_db(transaction=True)


def test_reversal_of_previous_installment_never_rolls_back_last_payment_or_settles(world):
    _, actor, aid, first, config, _, charges = arrange(world, mode="INSTALLMENTS")
    approve(config, aid)
    inbox = DjangoPaymentInbox()
    for installment in Installment.objects.filter(agreement_id=aid).order_by("sequence"):
        charges.create(actor, aid, installment.id, uuid4())
        charge = PaymentCharge.objects.get(installment_id=installment.id)
        event = event_for(charge, config)
        assert inbox.process(inbox.receive(event)) == "DONE"
        if installment.id == first.id:
            assert (
                inbox.process(
                    inbox.receive(
                        replace(event, kind=EventKind.REVERSED, external_event_id=str(uuid4()))
                    )
                )
                == "DONE"
            )
    total = Installment.objects.filter(agreement_id=aid).count()
    assert total > 1
    assert PaymentAllocation.objects.count() == PaymentTransaction.objects.count() == total
    assert InstallmentPaymentState.objects.filter(status="PAID").count() == total
    assert PaymentReconciliation.objects.filter(reason="REVERSED_PAYMENT").exists()
    assert Agreement.objects.get(id=aid).status != "SETTLED"
    assert not SettlementHold.objects.exists()
    with pytest.raises(PaymentError, match="financial_review_required"):
        consolidated(Agreement.objects.get(id=aid), timezone.now())


@pytest.mark.parametrize("kind", [EventKind.EXPIRED, EventKind.CANCELLED, EventKind.REVERSED])
def test_wrong_external_id_retains_event_and_does_not_mutate_charge(world, kind):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    before = (charge.status, charge.version, charge.pix, charge.external_id)
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(replace(event_for(charge, config), kind=kind, external_charge_id="wrong"))
    assert inbox.process(eid) == "PENDING"
    charge.refresh_from_db()
    assert (charge.status, charge.version, charge.pix, charge.external_id) == before
    assert PaymentWebhookEvent.objects.get(id=eid).failure_code == "CHARGE_IDENTITY_MISMATCH"
    assert not PaymentAllocation.objects.exists() and not PaymentReconciliation.objects.exists()


def test_consolidation_uses_same_financial_guard_as_overdue_scheduler(world):
    _, actor, aid, first, config, _, charges = arrange(world, mode="INSTALLMENTS")
    initialize_states(actor, aid)
    approve(config, aid)
    second = Installment.objects.filter(agreement_id=aid).order_by("sequence")[1]
    charges.reserve(actor, aid, second.id, uuid4())
    now = after_due(second)
    state = InstallmentPaymentState.objects.get(installment_id=second.id)
    assert DjangoOverdue(lambda: now).process(state.id) == "RECONCILIATION_REQUIRED"
    charges.create(actor, aid, first.id, uuid4())
    inbox = DjangoPaymentInbox(lambda: now)
    inbox.process(
        inbox.receive(event_for(PaymentCharge.objects.get(installment_id=first.id), config))
    )
    assert PaymentAllocation.objects.count() == 1
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"
    assert InstallmentPaymentState.objects.get(id=state.id).status == "PENDING"
    with pytest.raises(PaymentError, match="financial_review_required"):
        consolidated(Agreement.objects.get(id=aid), now)


def test_known_receipt_does_not_block_unrelated_obligation(world):
    _, actor, aid, first, config, _, charges = arrange(world, mode="INSTALLMENTS")
    charges.create(actor, aid, first.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.receive(event_for(PaymentCharge.objects.get(), config))
    second = Installment.objects.filter(agreement_id=aid).order_by("sequence")[1]
    agreement = Agreement.objects.get(id=aid)
    assert pending_receipts(agreement, first.id)
    assert not pending_receipts(agreement, second.id)
    eligible(agreement, second)
    charges.create(actor, aid, second.id, uuid4())
    assert PaymentCharge.objects.count() == 2
    approve(config, aid)
    third = Installment.objects.filter(agreement_id=aid).order_by("sequence")[2]
    assert (
        DjangoOverdue(lambda: after_due(third)).process(
            InstallmentPaymentState.objects.get(installment_id=third.id).id
        )
        == "OVERDUE"
    )


def test_unknown_receipt_conservatively_blocks_receiving_account(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    event = replace(event_for(PaymentCharge.objects.get(), config), external_reference="unknown")
    DjangoPaymentInbox().receive(event)
    assert pending_receipts(Agreement.objects.get(id=aid), installment.id)
    with pytest.raises(PaymentError, match="financial_review_required"):
        eligible(Agreement.objects.get(id=aid), installment)


def test_unknown_receipt_from_other_creditor_does_not_block_tenant(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    creditor = Creditor.objects.create(
        tenant_id=config.tenant_id,
        external_reference=uuid4().hex,
        legal_name="Synthetic other",
        display_name="Synthetic other",
        created_at=timezone.now(),
        updated_at=timezone.now(),
    )
    FinancialAccount.objects.create(
        tenant_id=config.tenant_id,
        creditor_id=creditor.id,
        provider=config.provider,
        account="other-account",
    )
    config.id, config.creditor_id, config.account = uuid4(), creditor.id, "other-account"
    config.save(force_insert=True)
    event = replace(event_for(PaymentCharge.objects.get(), config), external_reference="unknown")
    DjangoPaymentInbox().receive(event)
    agreement = Agreement.objects.get(id=aid)
    assert not pending_receipts(agreement)
    eligible(agreement, installment)


@pytest.mark.parametrize("kind", [EventKind.EXPIRED, EventKind.CANCELLED])
def test_uncorrelated_nonfinancial_event_remains_pending(world, kind):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    event = replace(
        event_for(PaymentCharge.objects.get(), config), kind=kind, external_reference="unknown"
    )
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event)
    assert inbox.process(eid) == "PENDING"
    assert PaymentWebhookEvent.objects.get(id=eid).failure_code == "UNKNOWN_CHARGE"
    assert PaymentCharge.objects.get().status == "PENDING"
    assert not PaymentTransaction.objects.exists()


@pytest.mark.parametrize("error", [TimeoutError, ConnectionError])
def test_financial_query_transport_failure_keeps_independent_durable_retry(world, error):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()

    def fail(query):
        raise error("synthetic transport failure")

    gateway.transactions = fail
    assert DjangoPaymentInbox().query(charge.id, gateway) == "AMBIGUOUS"
    row = PaymentQueryRecovery.objects.get()
    assert row.attempts == 1 and row.lease_until is None
    assert row.next_attempt_at > timezone.now() and row.failure_code == "AMBIGUOUS"
    assert PaymentCharge.objects.get().attempts == charge.attempts


def test_exhausted_emission_cannot_starve_financial_discovery(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    PaymentCharge.objects.filter(id=charge.id).update(
        attempts=8,
        next_attempt_at=timezone.now() + timedelta(days=1),
        lease_until=timezone.now() + timedelta(minutes=1),
    )
    event = event_for(charge, config)

    class Reader:
        def transactions(self, query):
            assert not connection.in_atomic_block
            return (event,)

    assert DjangoPaymentInbox().query(charge.id, Reader()) == "DONE"
    assert PaymentQueryRecovery.objects.get().attempts == 1
    assert PaymentCharge.objects.get().attempts == 8
    assert PaymentAllocation.objects.count() == 1
    assert Agreement.objects.get().status == "SETTLED"
    charge.refresh_from_db()
    assert (
        PaymentOutbox.objects.get(event_type="PaymentQueryCompleted").aggregate_version
        == charge.version
    )


def exhausted_query(world):
    _, actor, aid, installment, _config, gateway, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    row = PaymentQueryRecovery.objects.create(
        tenant_id=charge.tenant_id,
        charge_id=charge.id,
        attempts=8,
        attempt_id=uuid4(),
        next_attempt_at=timezone.now(),
    )
    return charge, row, gateway


def test_query_resume_is_scoped_audited_and_fenced_by_generation(world):
    charge, row, gateway = exhausted_query(world)
    inbox = DjangoPaymentInbox()
    assert inbox.query(charge.id, gateway) == "DEFERRED"
    call_command(
        "resume_payment_query",
        str(charge.tenant_id),
        str(charge.id),
        expected_generation=1,
        authorization_reference="ticket:NEG-8",
        operator_reference="operator:test",
        stdout=StringIO(),
    )
    row.refresh_from_db()
    assert row.attempts == 0 and row.generation == 2 and row.attempt_id is not None
    assert PaymentQueryResume.objects.get().generation == 2
    with pytest.raises(CommandError, match="recovery_not_exhausted_or_stale"):
        call_command(
            "resume_payment_query",
            str(charge.tenant_id),
            str(charge.id),
            expected_generation=1,
            authorization_reference="ticket:NEG-8",
            operator_reference="operator:test",
            stdout=StringIO(),
        )
    assert inbox.query(charge.id, gateway) == "DONE"
    assert not PaymentAllocation.objects.exists()
    charge.refresh_from_db()
    assert charge.status == "PENDING" and charge.attempts == 1


@pytest.mark.parametrize("invalid", ["tenant", "generation", "authorization", "lease"])
def test_resume_rejects_invalid_authority_or_active_worker(world, invalid):
    charge, row, _ = exhausted_query(world)
    if invalid == "lease":
        PaymentQueryRecovery.objects.filter(id=row.id).update(
            lease_until=timezone.now() + timedelta(minutes=1)
        )
    with pytest.raises(PaymentError):
        resume_query(
            uuid4() if invalid == "tenant" else charge.tenant_id,
            charge.id,
            0 if invalid == "generation" else 1,
            "invalid secret text" if invalid == "authorization" else "ticket:1",
            "operator:1",
        )
    assert not PaymentQueryResume.objects.exists()


def test_resume_audit_failure_rolls_back_budget_and_authorization(world, monkeypatch):
    charge, row, _ = exhausted_query(world)

    def fail(*args):
        raise AuditUnavailableError()

    monkeypatch.setattr("modules.payments.infrastructure.query_recovery.audit", fail)
    with pytest.raises(AuditUnavailableError):
        resume_query(charge.tenant_id, charge.id, 1, "ticket:1", "operator:1")
    row.refresh_from_db()
    assert row.attempts == 8 and row.generation == 1
    assert not PaymentQueryResume.objects.exists()


def test_query_worker_cannot_overwrite_newer_lease(world):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    newer = uuid4()

    def transactions(query):
        PaymentQueryRecovery.objects.filter(charge_id=charge.id).update(attempt_id=newer)
        return ()

    gateway.transactions = transactions
    assert DjangoPaymentInbox().query(charge.id, gateway) == "FENCED"
    assert PaymentQueryRecovery.objects.get().attempt_id == newer
    assert PaymentQueryRecovery.objects.get().lease_until is not None


@pytest.mark.parametrize("field,value", [("tenant_id", uuid4()), ("attempts", 0)])
def test_sql_rejects_scope_corruption_and_unauthorized_budget_reset(world, field, value):
    _, row, _ = exhausted_query(world)
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentQueryRecovery.objects.filter(id=row.id).update(**{field: value})
    row.refresh_from_db()
    assert row.attempts == 8
