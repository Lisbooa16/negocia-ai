from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.domain.enums import CreditorStatus, TenantStatus
from modules.tenancy.infrastructure.django import models


def tenant_entity(row: models.Tenant) -> Tenant:
    return Tenant(
        row.id, row.name, row.slug, TenantStatus(row.status), row.created_at, row.updated_at
    )


def creditor_entity(row: models.Creditor) -> Creditor:
    return Creditor(
        row.id,
        row.tenant_id,
        row.external_reference,
        row.legal_name,
        row.display_name,
        CreditorStatus(row.status),
        row.created_at,
        row.updated_at,
    )
