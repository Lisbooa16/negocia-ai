from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor
from modules.tenancy.domain.enums import CreditorStatus

from .django_tenant_repository import DjangoTenantRepository
from .mapping import creditor_entity
from .tenant_scope import creditor_scope


class DjangoAdministrativeCreditorReader:
    def list_for_administration(
        self, context: TenantContext, status: CreditorStatus | None = None
    ) -> list[Creditor]:
        require_context(context)
        DjangoTenantRepository().get_by_id(context.tenant_id)
        rows = creditor_scope(context)
        if status is not None:
            rows = rows.filter(status=CreditorStatus(status))
        return [creditor_entity(row) for row in rows.order_by("external_reference", "id")]
