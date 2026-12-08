from django.core.management.base import BaseCommand, CommandError

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_scope
from modules.identity.application.use_cases.bootstrap_manager import BootstrapManager
from modules.identity.domain.exceptions import BootstrapConflictError
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.infrastructure.audit import validate_actor_ref


class Command(BaseCommand):
    help = (
        "Provision an existing active user as the first tenant manager (operational access only)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--tenant-slug", required=True)
        parser.add_argument("--username", required=True)
        parser.add_argument("--actor-ref", required=True, type=validate_actor_ref)

    def handle(self, *args, **options):
        with correlation_scope():
            return self._handle(*args, **options)

    def _handle(self, *args, **options):
        # Passwords are deliberately handled only by Django createsuperuser/changepassword.
        try:
            membership = BootstrapManager(DjangoMembershipRepository()).execute(
                options["tenant_slug"],
                options["username"],
                options["actor_ref"],
            )
        except AuditUnavailableError as exc:
            raise CommandError("Audit temporarily unavailable; operation rolled back.") from exc
        except BootstrapConflictError as exc:
            security_event(
                "membership.bootstrap", result="rejected", actor_ref=options["actor_ref"]
            )
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{membership.id} {membership.role} {membership.status}")
