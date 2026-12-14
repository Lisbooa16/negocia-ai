from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from modules.agreements.infrastructure.django.models import OutboxEvent
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    OutboxDelivery,
    OutboxReceipt,
)
from modules.payments.infrastructure.outbox import DjangoPaymentOutbox
from tests.integration.payments.test_flow import arrange

pytestmark = pytest.mark.django_db(transaction=True)


def test_agreement_created_consumption_is_durable_and_idempotent(world):
    arrange(world)
    service = DjangoPaymentOutbox()
    event = OutboxEvent.objects.get()
    assert service.consume_agreement_created(event.id)
    assert not service.consume_agreement_created(event.id)
    assert OutboxReceipt.objects.count() == InstallmentPaymentState.objects.count() == 1


def test_publish_outside_locks_and_timeout_retry_keeps_event_identity(world):
    arrange(world)
    source = OutboxEvent.objects.get()
    calls = []
    service = DjangoPaymentOutbox()

    class Publisher:
        def publish(self, envelope):
            assert not connection.in_atomic_block and envelope.id == source.id
            calls.append(envelope.id)
            service.consume_agreement_created(envelope.id)
            if len(calls) == 1:
                raise TimeoutError()

    service.publisher = Publisher()
    assert service.prepare("AGREEMENTS") == str(source.id)
    delivery = OutboxDelivery.objects.get()
    assert service.deliver(delivery.id) == "PENDING"
    OutboxDelivery.objects.filter(id=delivery.id).update(next_attempt_at=timezone.now())
    assert service.deliver(delivery.id) == "SENT"
    assert service.deliver(delivery.id) == "SENT"
    assert calls == [source.id, source.id] and OutboxReceipt.objects.count() == 1


@pytest.mark.parametrize("kind", ["projections", "charges", "transactions", "inbox"])
def test_bounded_recovery_commands(world, kind):
    arrange(world)
    out = StringIO()
    call_command("recover_payments", kind, limit=1, stdout=out)
    assert '"failed": 0' in out.getvalue()


def test_scheduler_and_dispatch_commands_fail_closed_without_policy_or_destination(world):
    arrange(world)
    call_command("recover_payments", "projections", stdout=StringIO())
    call_command("process_overdue_installments", limit=1, stdout=StringIO())
    call_command("dispatch_payment_events", origin="AGREEMENTS", limit=1, stdout=StringIO())
    delivery = OutboxDelivery.objects.get()
    assert delivery.status == "PENDING" and delivery.failure_code == "DELIVERY_UNAVAILABLE"
