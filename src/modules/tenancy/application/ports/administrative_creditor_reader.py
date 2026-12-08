from typing import Protocol

from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class AdministrativeCreditorReader(Protocol):
    """Privileged, read-only operational access, including suspended tenants."""

    def list_for_administration(
        self, context: TenantContext, status: CreditorStatus | None = None
    ) -> list[Creditor]: ...
