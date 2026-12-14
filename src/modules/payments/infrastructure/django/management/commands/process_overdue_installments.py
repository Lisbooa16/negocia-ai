import json
from uuid import UUID

from django.core.management.base import BaseCommand

from modules.payments.infrastructure.overdue import DjangoOverdue


class Command(BaseCommand):
    help = "Process one bounded overdue page; requires approved immutable tolerance bindings."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--cursor", type=UUID)

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(DjangoOverdue().batch(options["limit"], options["cursor"])))
