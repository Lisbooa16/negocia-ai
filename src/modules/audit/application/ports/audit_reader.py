from typing import Protocol

from modules.audit.application.query import AuditFilters, AuditPage, AuditPagination
from modules.tenancy.application.tenant_context import TenantContext


class AuditReader(Protocol):
    def list_page(
        self, context: TenantContext, filters: AuditFilters, pagination: AuditPagination
    ) -> AuditPage: ...
