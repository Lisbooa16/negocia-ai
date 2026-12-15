import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from modules.agreements.infrastructure.django.models import OutboxEvent
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import DjangoCharges
from modules.payments.infrastructure.consolidation import DjangoPaymentConsolidation
from modules.payments.infrastructure.django.models import (
    PaymentCharge,
    PaymentConsolidationWork,
    PaymentQueryRecovery,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.gateways import UnavailableTransactionReader
from modules.payments.infrastructure.outbox import DjangoPaymentOutbox
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from modules.tenancy.infrastructure.django.models import Tenant


class Command(BaseCommand):
    help = "Recover one bounded payment page. No real provider is composed."

    def add_arguments(self, parser):
        parser.add_argument(
            "kind", choices=["charges", "transactions", "inbox", "projections", "consolidations"]
        )
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--cursor", type=UUID)

    def handle(self, *args, **options):
        limit, cursor, kind = options["limit"], options["cursor"], options["kind"]
        if not 1 <= limit <= 1000:
            raise CommandError("invalid_batch_limit")
        rows: QuerySet[Any]
        if kind == "projections":
            rows = OutboxEvent.objects.all()
        elif kind == "consolidations":
            rows = PaymentConsolidationWork.objects.filter(
                status="PENDING", next_attempt_at__lte=timezone.now()
            )
        elif kind in {"charges", "transactions"}:
            rows = PaymentCharge.objects.filter(
                status__in=["CREATING", "UNKNOWN", "PENDING", "EXPIRED", "CANCELLED", "CONFIRMED"],
                attempts__lt=8,
                next_attempt_at__lte=timezone.now(),
            )
        else:
            rows = PaymentWebhookEvent.objects.filter(
                status="PENDING", attempts__lt=8, next_attempt_at__lte=timezone.now()
            )
        if kind == "transactions":
            deferred = PaymentQueryRecovery.objects.filter(charge_id=OuterRef("id")).filter(
                Q(attempts__gte=8)
                | Q(next_attempt_at__gt=timezone.now())
                | Q(lease_until__gt=timezone.now())
            )
            rows = PaymentCharge.objects.annotate(query_deferred=Exists(deferred)).filter(
                query_deferred=False
            )
        if cursor:
            rows = rows.filter(id__gt=cursor)
        ids = list(rows.order_by("id").values_list("id", flat=True)[:limit])
        failed = 0
        for pk in ids:
            try:
                if kind == "charges":
                    DjangoCharges().recover(pk)
                elif kind == "transactions":
                    DjangoPaymentInbox().query(pk, UnavailableTransactionReader())
                elif kind == "consolidations":
                    DjangoPaymentConsolidation().recover(pk)
                elif kind == "inbox":
                    DjangoPaymentInbox().process(pk)
                else:
                    DjangoPaymentOutbox().consume_agreement_created(pk)
            except (PaymentError, AuditUnavailableError, DatabaseError):
                failed += 1
                if kind == "inbox":
                    # Retry accounting survives a failed financial transaction. It never marks DONE.
                    event_row = PaymentWebhookEvent.objects.get(id=pk)
                    with transaction.atomic():
                        Tenant.objects.select_for_update().get(id=event_row.tenant_id)
                        event_row = PaymentWebhookEvent.objects.select_for_update().get(id=pk)
                        if event_row.status != "DONE" and event_row.attempts < 8:
                            event_row.attempts += 1
                            DjangoPaymentInbox().defer(event_row, "PROCESSING_UNAVAILABLE")
        self.stdout.write(
            json.dumps(
                {"selected": len(ids), "failed": failed, "cursor": str(ids[-1]) if ids else None}
            )
        )
