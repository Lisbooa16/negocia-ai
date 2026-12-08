from modules.tenancy.application.ports.administrative_creditor_reader import (
    AdministrativeCreditorReader,
)
from modules.tenancy.application.ports.tenant_repository import TenantRepository
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus


class ListCreditorsForAdministration:
    """Internal read-only operation, never a business HTTP authorization path."""

    def __init__(self, tenants: TenantRepository, creditors: AdministrativeCreditorReader) -> None:
        self.tenants, self.creditors = tenants, creditors

    def execute(
        self, context: TenantContext, status: CreditorStatus | None = None
    ) -> list[Creditor]:
        require_context(context)
        self.tenants.get_by_id(context.tenant_id)
        return self.creditors.list_for_administration(context, status)
