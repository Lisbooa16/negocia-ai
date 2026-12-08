from argparse import ArgumentParser
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.tenancy.application.resolve_operational_context import ResolveOperationalContext
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.application.use_cases.change_creditor_status import ChangeCreditorStatus
from modules.tenancy.application.use_cases.change_tenant_status import ChangeTenantStatus
from modules.tenancy.application.use_cases.create_creditor import CreateCreditor
from modules.tenancy.application.use_cases.create_tenant import CreateTenant
from modules.tenancy.application.use_cases.list_creditors_for_administration import (
    ListCreditorsForAdministration,
)
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.domain.exceptions import TenancyError
from modules.tenancy.infrastructure.audit import event, operational_actor, validate_actor_ref
from modules.tenancy.infrastructure.repositories.django_administrative_creditor_reader import (
    DjangoAdministrativeCreditorReader,
)
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)


class OperationalCommand(BaseCommand):
    action: str = ""

    def add_arguments(self, parser: ArgumentParser) -> None:
        if self.action != "list_creditors":
            parser.add_argument(
                "--actor-ref",
                type=validate_actor_ref,
                help="Declared operational identifier; does not authenticate the operator",
            )
        if self.action == "create_tenant":
            parser.add_argument("--name", required=True)
            parser.add_argument("--slug", required=True)
        else:
            parser.add_argument("--tenant-slug", required=True)
        if self.action == "create_creditor":
            parser.add_argument("--external-reference", required=True)
            parser.add_argument("--legal-name", required=True)
            parser.add_argument("--display-name", default="")
        if self.action == "change_creditor_status":
            parser.add_argument("--creditor-id", required=True, type=UUID)
        if self.action.startswith("change_") or self.action == "list_creditors":
            choices = list(
                TenantStatus if self.action == "change_tenant_status" else CreditorStatus
            )
            parser.add_argument(
                "--status", choices=choices, required=self.action.startswith("change_")
            )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            with operational_actor(options.get("actor_ref")):
                self._execute(**options)
        except AuditUnavailableError as exc:
            raise CommandError("Audit temporarily unavailable; operation rolled back.") from exc
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

    def _execute(self, **options: Any) -> None:
        tenants, creditors = DjangoTenantRepository(), DjangoCreditorRepository()
        tenant_id = None
        try:
            if self.action == "create_tenant":
                tenant = CreateTenant(tenants).execute(options["name"], options["slug"])
                self.stdout.write(f"{tenant.id} {tenant.slug} {tenant.status}")
                return
            tenant_id = tenants.get_by_slug(options["tenant_slug"]).id
            if self.action == "create_creditor":
                creditor = CreateCreditor(tenants, creditors).execute(
                    ResolveOperationalContext(tenants).execute(tenant_id),
                    options["external_reference"],
                    options["legal_name"],
                    options["display_name"],
                )
                self.stdout.write(f"{creditor.id} {creditor.external_reference} {creditor.status}")
            elif self.action == "list_creditors":
                status = CreditorStatus(options["status"]) if options["status"] else None
                for creditor in ListCreditorsForAdministration(
                    tenants, DjangoAdministrativeCreditorReader()
                ).execute(TenantContext(tenant_id), status):
                    self.stdout.write(
                        f"{creditor.id} {creditor.external_reference} {creditor.status}"
                    )
            elif self.action == "change_tenant_status":
                tenant = ChangeTenantStatus(tenants).execute(
                    tenant_id, TenantStatus(options["status"])
                )
                self.stdout.write(f"{tenant.id} {tenant.status}")
            else:
                creditor = ChangeCreditorStatus(tenants, creditors).execute(
                    ResolveOperationalContext(tenants).execute(tenant_id),
                    options["creditor_id"],
                    CreditorStatus(options["status"]),
                )
                self.stdout.write(f"{creditor.id} {creditor.status}")
        except TenancyError as exc:
            event(
                self.action if self.action != "list_creditors" else "access.denied",
                None,
                None,
                "rejected" if self.action != "list_creditors" else "scope",
            )
            raise CommandError(str(exc)) from exc
