import json
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import OutboxEvent
from modules.payments.domain.contracts import PaymentError
from modules.payments.domain.outbox import EventPublisher, OutboxEnvelope
from modules.payments.infrastructure.charges import (
    audit,
    autocommit,
    emit,
    initialize,
    locked_agreement,
)
from modules.payments.infrastructure.django.models import (
    OutboxDelivery,
    OutboxReceipt,
    PaymentOutbox,
)
from modules.tenancy.infrastructure.django.models import Tenant


class UnavailableEventPublisher:
    def publish(self, envelope):
        raise PaymentError("event_delivery_unavailable")


def source(origin):
    if origin not in {"AGREEMENTS", "PAYMENTS"}:
        raise PaymentError("invalid_outbox_origin", 400)
    return OutboxEvent if origin == "AGREEMENTS" else PaymentOutbox


class DjangoPaymentOutbox:
    def __init__(self, publisher: EventPublisher | None = None, clock=None):
        self.publisher = publisher or UnavailableEventPublisher()
        self.clock = clock or timezone.now

    def prepare(self, origin, limit=100, cursor=None):
        autocommit()
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise PaymentError("invalid_batch_limit", 400)
        rows = source(origin).objects.order_by("id")
        if cursor:
            rows = rows.filter(id__gt=cursor)
        page = list(rows[:limit])
        for row in page:
            with transaction.atomic():
                Tenant.objects.select_for_update().get(id=row.tenant_id)
                OutboxDelivery.objects.get_or_create(
                    origin=origin,
                    event_id=row.id,
                    defaults={"tenant_id": row.tenant_id, "next_attempt_at": self.clock()},
                )
        return str(page[-1].id) if page else None

    def deliver(self, delivery_id):
        autocommit()
        preliminary = OutboxDelivery.objects.get(id=delivery_id)
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            row = OutboxDelivery.objects.select_for_update().get(id=delivery_id)
            if (
                row.status != "PENDING"
                or row.attempts >= 8
                or row.next_attempt_at > self.clock()
                or (row.lease_until and row.lease_until > self.clock())
            ):
                return row.status
            event = source(row.origin).objects.get(id=row.event_id, tenant_id=row.tenant_id)
            envelope = OutboxEnvelope(
                event.id,
                event.tenant_id,
                event.aggregate_id,
                event.aggregate_version,
                event.event_type,
                event.schema_version,
                event.occurred_at,
                event.correlation_id,
                json.dumps(event.payload, sort_keys=True, separators=(",", ":")),
            )
            attempt = uuid4()
            row.attempt_id, row.lease_until = attempt, self.clock() + timedelta(seconds=60)
            row.attempts += 1
            row.save()
        failure = ""
        try:
            self.publisher.publish(envelope)
        except (PaymentError, TimeoutError, ConnectionError):
            failure = "DELIVERY_UNAVAILABLE"
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            row = OutboxDelivery.objects.select_for_update().get(id=delivery_id)
            if row.attempt_id != attempt:
                return "FENCED"
            row.lease_until, row.failure_code = None, failure
            if not failure:
                row.status, row.delivered_at = "SENT", self.clock()
            else:
                row.status = "FAILED" if row.attempts >= 8 else "PENDING"
                row.next_attempt_at = self.clock() + timedelta(
                    seconds=min(3600, 30 * 2**row.attempts)
                )
            row.save()
            return row.status

    def consume_agreement_created(self, event_id):
        autocommit()
        event = OutboxEvent.objects.get(id=event_id)
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=event.tenant_id)
            if OutboxReceipt.objects.filter(
                origin="AGREEMENTS", event_id=event.id, consumer="payment-projections-v1"
            ).exists():
                return False
            agreement = locked_agreement(event.tenant_id, event.aggregate_id)
            initialize(agreement)
            OutboxReceipt.objects.create(
                tenant_id=event.tenant_id,
                origin="AGREEMENTS",
                event_id=event.id,
                consumer="payment-projections-v1",
                received_at=self.clock(),
            )
            audit("payment.projection.initialize", event.tenant_id, agreement.id)
            emit(
                event.tenant_id,
                agreement.id,
                "PaymentProjectionInitialized",
                agreement.id,
                agreement.version,
            )
            return True
