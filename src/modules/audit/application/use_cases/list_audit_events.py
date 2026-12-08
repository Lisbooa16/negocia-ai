from modules.audit.application.ports.audit_reader import AuditReader
from modules.audit.application.query import AuditFilters, AuditPage, AuditPagination
from modules.tenancy.application.tenant_context import TenantContext, require_context


class ListAuditEvents:
    def __init__(self, reader: AuditReader) -> None:
        self.reader = reader

    def execute(
        self, context: TenantContext, filters: AuditFilters, pagination: AuditPagination
    ) -> AuditPage:
        require_context(context)
        filters.__post_init__()
        pagination.__post_init__()
        return self.reader.list_page(context, filters, pagination)
