import json
from uuid import UUID

from django.core.management.base import BaseCommand
from django.utils import timezone

from modules.payments.infrastructure.django.models import OutboxDelivery
from modules.payments.infrastructure.outbox import DjangoPaymentOutbox


class Command(BaseCommand):
    help = "Prepare and attempt one bounded outbox page; external destination defaults unavailable."

    def add_arguments(self, parser):
        parser.add_argument("--origin", choices=["AGREEMENTS", "PAYMENTS"], default="PAYMENTS")
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--cursor", type=UUID)

    def handle(self, *args, **options):
        dispatcher = DjangoPaymentOutbox()
        cursor = dispatcher.prepare(options["origin"], options["limit"], options["cursor"])
        ids = list(
            OutboxDelivery.objects.filter(
                origin=options["origin"], status="PENDING", next_attempt_at__lte=timezone.now()
            )
            .order_by("id")
            .values_list("id", flat=True)[: options["limit"]]
        )
        counts: dict[str, int] = {}
        for pk in ids:
            status = dispatcher.deliver(pk)
            counts[status] = counts.get(status, 0) + 1
        self.stdout.write(json.dumps({"cursor": cursor, "counts": counts}))
