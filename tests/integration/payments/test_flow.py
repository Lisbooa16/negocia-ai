from dataclasses import asdict, replace
from uuid import UUID, uuid4

import pytest
from django.db import connection, transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.payments.domain.contracts import Capabilities, EventKind, PaymentError, VerifiedEvent
from modules.payments.infrastructure.charges import DjangoCharges
from modules.payments.infrastructure.django.models import (
    FinancialAccount,
    FinancialConfiguration,
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentReconciliation,
    PaymentTransaction,
    PaymentWebhookEvent,
    SettlementHold,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.agreements.test_formalization import setup
from tests.unit.payments.fake import FakePaymentGateway

pytestmark = pytest.mark.django_db(transaction=True)


class ApprovedTestPolicy:
    def authorize(self, agreement, installment, now):
        return None


class NetworkBoundaryGateway(FakePaymentGateway):
    def get_charge(self, query):
        assert not connection.in_atomic_block
        return super().get_charge(query)

    def create_charge(self, command):
        assert not connection.in_atomic_block
        return super().create_charge(command)


def arrange(world, mode="CASH", gateway_mode="success", with_configuration=True):
    repo, actor, cmd, debt, *_ = setup(world, mode=mode)
    result = repo.accept(actor, cmd)
    agreement_id = UUID(result["id"])
    installment = Installment.objects.filter(agreement_id=agreement_id).order_by("sequence").first()
    FinancialAccount.objects.create(
        tenant_id=debt.tenant_id,
        creditor_id=debt.creditor_id,
        provider="synthetic",
        account="synthetic-account",
    )
    config = None
    if with_configuration:
        config = FinancialConfiguration.objects.create(
            tenant_id=debt.tenant_id,
            creditor_id=debt.creditor_id,
            version=1,
            provider="synthetic",
            account="synthetic-account",
            capabilities=asdict(Capabilities(*([True] * 8))),
            operational=True,
            credential_reference="env:SYNTHETIC",
            webhook_secret_reference="env:SYNTHETIC_WEBHOOK",
            expiration_seconds=600,
            created_at=timezone.now(),
        )
    gateway = NetworkBoundaryGateway(gateway_mode)
    charges = DjangoCharges(gateway, ApprovedTestPolicy())
    return repo, actor, agreement_id, installment, config, gateway, charges


def event_for(charge, config, amount=None, transaction_id=None, event_id=None):
    from modules.shared.domain.currency import Currency
    from modules.shared.domain.money import Money

    return VerifiedEvent(
        config.id,
        event_id or str(uuid4()),
        transaction_id or str(uuid4()),
        charge.external_id or "external",
        charge.external_reference,
        config.account,
        EventKind.CONFIRMED,
        amount if amount is not None else Money(charge.amount, Currency.BRL).cents,
        "BRL",
        timezone.now(),
        "synthetic-evidence",
    )


def test_cash_end_to_end_receipt_replay_and_settlement(world):
    repo, actor, aid, installment, config, gateway, charges = arrange(world)
    before = repo.get(actor, aid, receipt=True)
    key = uuid4()
    response = charges.create(actor, aid, installment.id, key)
    assert response["status"] == "PENDING" and response["pix_copy_paste"]
    assert charges.create(actor, aid, installment.id, key)["replayed"]
    assert len(gateway.calls) == 1
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    event = event_for(charge, config)
    eid = inbox.receive(event)
    assert inbox.receive(event) == eid
    assert inbox.process(eid) == "DONE"
    assert inbox.process(eid) == "DONE"
    assert Agreement.objects.get(id=aid).status == "SETTLED"
    assert InstallmentPaymentState.objects.get().status == "PAID"
    assert PaymentTransaction.objects.count() == PaymentAllocation.objects.count() == 1
    assert SettlementHold.objects.get().debt_id == charge.debt_id
    assert repo.get(actor, aid, receipt=True) == before
    assert not charges.get(actor, charge.id)["pix_copy_paste"]
    assert charges.create(actor, aid, installment.id, key)["replayed"]


@pytest.mark.parametrize("mode", ["timeout_after", "lost_response"])
def test_timeout_recovers_same_external_key(world, mode):
    _, actor, aid, installment, _, gateway, charges = arrange(world, gateway_mode=mode)
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["status"] == "UNKNOWN" and not response["pix_copy_paste"]
    charge = PaymentCharge.objects.get()
    with pytest.raises(PaymentError, match="charge_already_reserved"):
        charges.reserve(actor, aid, installment.id, uuid4())
    PaymentCharge.objects.filter(id=charge.id).update(next_attempt_at=timezone.now())
    charges.recover(charge.id)
    charge.refresh_from_db()
    assert charge.status == "PENDING" and len(gateway.calls) == 1


@pytest.mark.parametrize("delta,reason", [(-1, "PARTIAL_PAYMENT"), (1, "OVERPAYMENT")])
def test_divergence_preserves_money_without_allocation(world, delta, reason):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    event = event_for(charge, config)
    event = replace(event, amount_cents=event.amount_cents + delta)
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event))
    assert PaymentTransaction.objects.get().amount_cents == event.amount_cents
    assert PaymentReconciliation.objects.get().reason == reason
    assert not PaymentAllocation.objects.exists()
    assert Agreement.objects.get(id=aid).status == "PENDING_PAYMENT"


def test_two_events_same_transaction_and_two_distinct_payments(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    event = event_for(charge, config)
    inbox.process(inbox.receive(event))
    inbox.process(inbox.receive(replace(event, external_event_id=str(uuid4()))))
    assert PaymentTransaction.objects.count() == PaymentAllocation.objects.count() == 1
    inbox.process(
        inbox.receive(
            replace(event, external_event_id=str(uuid4()), external_transaction_id=str(uuid4()))
        )
    )
    assert PaymentTransaction.objects.count() == 2 and PaymentAllocation.objects.count() == 1
    assert PaymentReconciliation.objects.filter(reason="DUPLICATE_FINANCIAL_PAYMENT").exists()


def test_conflicting_event_commits_incident_without_overwrite(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    event = event_for(PaymentCharge.objects.get(), config)
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event)
    with pytest.raises(PaymentError, match="webhook_identity_conflict"):
        inbox.receive(replace(event, amount_cents=event.amount_cents + 1))
    assert PaymentWebhookEvent.objects.get(id=eid).normalized["amount_cents"] == event.amount_cents


def test_audit_failure_rolls_back_processing_but_preserves_inbox(world, monkeypatch):
    from modules.audit.domain.exceptions import AuditUnavailableError

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event_for(PaymentCharge.objects.get(), config))

    def fail(*args, **kwargs):
        raise AuditUnavailableError()

    monkeypatch.setattr("modules.payments.infrastructure.reconciliation.audit", fail)
    with pytest.raises(AuditUnavailableError):
        inbox.process(eid)
    assert not PaymentTransaction.objects.exists() and not PaymentAllocation.objects.exists()
    assert PaymentWebhookEvent.objects.get(id=eid).status == "PENDING"


def test_outer_transaction_rejected_before_network(world):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    with transaction.atomic(), pytest.raises(PaymentError, match="payment_requires_autocommit"):
        charges.create(actor, aid, installment.id, uuid4())
    assert not gateway.calls and not PaymentCharge.objects.exists()
