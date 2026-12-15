from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.utils import timezone

from modules.payments.domain.contracts import EventKind, PaymentError
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentReconciliation,
    PaymentTransaction,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


def test_webhook_before_create_response_confirms_without_second_emission(world):
    _, actor, aid, installment, config, gateway, charges = arrange(world)
    cid, replay = charges.reserve(actor, aid, installment.id, uuid4())
    assert not replay
    charge = PaymentCharge.objects.get(id=cid)
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(charge, config)))
    charges.recover(cid)
    assert not gateway.calls
    assert PaymentCharge.objects.get().status == "CONFIRMED"


def test_unknown_reference_retains_fact_pending_decision_and_retries(world):
    _, _, _, _, config, _, _ = arrange(world)
    event = event_for(
        type(
            "Reservation",
            (),
            {"external_id": None, "external_reference": str(uuid4()), "amount": 1},
        )(),
        config,
        amount=100,
    )
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event)
    assert inbox.process(eid) == "PENDING"
    assert PaymentTransaction.objects.count() == 1
    assert PaymentReconciliation.objects.get().status == "PENDING"
    assert not PaymentAllocation.objects.exists()
    PaymentWebhookEvent.objects.filter(id=eid).update(next_attempt_at=timezone.now())
    assert inbox.process(eid) == "PENDING"
    assert PaymentTransaction.objects.count() == PaymentReconciliation.objects.count() == 1


@pytest.mark.parametrize("status", ["EXPIRED", "CANCELLED"])
def test_late_confirmation_preserved_and_old_events_never_regress(world, status):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    PaymentCharge.objects.filter(id=charge.id).update(status=status, version=charge.version + 1)
    inbox = DjangoPaymentInbox()
    event = event_for(charge, config)
    inbox.process(inbox.receive(event))
    inbox.process(
        inbox.receive(replace(event, kind=EventKind.EXPIRED, external_event_id=str(uuid4())))
    )
    assert PaymentCharge.objects.get().status == "CONFIRMED"
    assert InstallmentPaymentState.objects.get().status == "PAID"


def test_reversal_preserves_original_fact_and_allocation(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    event = event_for(PaymentCharge.objects.get(), config)
    inbox.process(inbox.receive(event))
    inbox.process(
        inbox.receive(replace(event, kind=EventKind.REVERSED, external_event_id=str(uuid4())))
    )
    assert PaymentTransaction.objects.count() == PaymentAllocation.objects.count() == 1
    assert PaymentReconciliation.objects.filter(reason="REVERSED_PAYMENT").exists()


def test_transaction_query_uses_same_recognition_without_network_locks(world):
    _, actor, aid, installment, config, _gateway, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    event = event_for(charge, config)

    class Reader:
        def transactions(self, query):
            assert not connection.in_atomic_block
            assert query.external_reference == charge.external_reference
            return (event,)

    PaymentCharge.objects.filter(id=charge.id).update(next_attempt_at=timezone.now())
    assert DjangoPaymentInbox().query(charge.id, Reader()) == "DONE"
    assert PaymentTransaction.objects.count() == PaymentAllocation.objects.count() == 1


def test_webhook_verifier_sees_original_bytes_and_rejects_unverified(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    event = event_for(PaymentCharge.objects.get(), config)

    class Verifier:
        def verify(self, body, headers, configuration):
            assert not connection.in_atomic_block
            assert body == b'{ "original": true }'
            assert configuration.id == config.id
            if headers.get("X-Synthetic-Auth") != "verified":
                raise PaymentError("invalid_signature", 403)
            return event

    inbox = DjangoPaymentInbox()
    with pytest.raises(PaymentError, match="invalid_signature"):
        inbox.receive_webhook(b'{ "original": true }', {}, config.id, Verifier())
    assert not PaymentWebhookEvent.objects.exists()
    eid = inbox.receive_webhook(
        b'{ "original": true }', {"X-Synthetic-Auth": "verified"}, config.id, Verifier()
    )
    assert PaymentWebhookEvent.objects.get(id=eid).status == "PENDING"


def test_crash_after_provider_effect_and_audit_failure_are_recoverable(world, monkeypatch):
    from modules.audit.domain.exceptions import AuditUnavailableError

    _, actor, aid, installment, _, gateway, charges = arrange(world)
    cid, _ = charges.reserve(actor, aid, installment.id, uuid4())
    command = charges.command(PaymentCharge.objects.get())
    gateway.create_charge(command)

    def fail(*args, **kwargs):
        if args[0] == "payment.charge.create":
            raise AuditUnavailableError()

    with monkeypatch.context() as patch:
        patch.setattr("modules.payments.infrastructure.charges.audit", fail)
        with pytest.raises(AuditUnavailableError):
            charges.recover(cid)
    assert PaymentCharge.objects.get().status == "CREATING"
    PaymentCharge.objects.filter(id=cid).update(lease_until=timezone.now() - timedelta(seconds=1))
    charges.recover(cid)
    assert PaymentCharge.objects.get().status == "PENDING" and len(gateway.calls) == 1
