from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.query_recovery import resume_query


class Command(BaseCommand):
    help = "Restricted operator command: resume exhausted read-only queries with approved evidence."

    def add_arguments(self, parser):
        parser.add_argument("tenant", type=UUID)
        parser.add_argument("charge", type=UUID)
        parser.add_argument("--expected-generation", type=int, required=True)
        parser.add_argument("--authorization-reference", required=True)
        parser.add_argument("--operator-reference", required=True)

    def handle(self, *args, **options):
        try:
            generation = resume_query(
                options["tenant"],
                options["charge"],
                options["expected_generation"],
                options["authorization_reference"],
                options["operator_reference"],
            )
        except PaymentError as error:
            raise CommandError(error.code) from error
        self.stdout.write(f"generation={generation}")
