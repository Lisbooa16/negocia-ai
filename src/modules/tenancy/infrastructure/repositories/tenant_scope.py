from django.db.models import QuerySet

from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.infrastructure.django.models import Creditor


def creditor_scope(context: TenantContext) -> QuerySet[Creditor]:
    """Internal query builder; never expose its mutable QuerySet through a port."""
    require_context(context)
    return Creditor.objects.filter(tenant_id=context.tenant_id)
