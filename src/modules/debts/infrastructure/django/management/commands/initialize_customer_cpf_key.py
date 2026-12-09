from django.core.management.base import BaseCommand, CommandError

from modules.debts.domain.exceptions import CustomerKeyUnavailableError
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import initialize_key


class Command(BaseCommand):
    help = (
        "Initialize or verify the Customer CPF key trust anchor; never rotate existing identities."
    )

    def handle(self, *args, **options):
        try:
            initialize_key()
        except CustomerKeyUnavailableError as exc:
            raise CommandError("Customer identity configuration unavailable") from exc
        self.stdout.write(self.style.SUCCESS("Customer identity configuration verified."))
