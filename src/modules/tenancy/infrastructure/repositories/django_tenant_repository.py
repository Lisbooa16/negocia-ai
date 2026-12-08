from uuid import UUID

from django.db import IntegrityError, transaction

from modules.tenancy.domain.entities import Tenant, normalize_slug
from modules.tenancy.domain.enums import TenantStatus
from modules.tenancy.domain.exceptions import DuplicateSlugError, TenantNotFoundError
from modules.tenancy.infrastructure.audit import event
from modules.tenancy.infrastructure.django import models

from .integrity import is_unique_violation
from .mapping import tenant_entity


class DjangoTenantRepository:
    def create(self, tenant: Tenant) -> Tenant:
        try:
            with transaction.atomic():
                models.Tenant.objects.create(
                    id=tenant.id,
                    name=tenant.name,
                    slug=tenant.slug,
                    status=tenant.status,
                    created_at=tenant.created_at,
                    updated_at=tenant.updated_at,
                )
                event("tenant.create", tenant.id, tenant.id)
        except IntegrityError as exc:
            if is_unique_violation(exc, "tenancy_tenant_slug_key", "tenancy_tenant.slug"):
                event("tenant.create", tenant.id, tenant.id, "duplicate")
                raise DuplicateSlugError("Slug already exists") from exc
            raise
        return tenant

    def get_by_id(self, tenant_id: UUID) -> Tenant:
        try:
            return tenant_entity(models.Tenant.objects.get(pk=tenant_id))
        except models.Tenant.DoesNotExist as exc:
            raise TenantNotFoundError("Tenant not found") from exc

    def get_by_slug(self, slug: str) -> Tenant:
        try:
            return tenant_entity(models.Tenant.objects.get(slug=normalize_slug(slug)))
        except models.Tenant.DoesNotExist as exc:
            raise TenantNotFoundError("Tenant not found") from exc

    def update_status(self, tenant_id: UUID, status: TenantStatus) -> Tenant:
        with transaction.atomic():
            try:
                current = tenant_entity(models.Tenant.objects.select_for_update().get(pk=tenant_id))
            except models.Tenant.DoesNotExist as exc:
                raise TenantNotFoundError("Tenant not found") from exc
            changed = current.change_status(status)
            if changed is not current:
                models.Tenant.objects.filter(pk=tenant_id).update(
                    status=changed.status, updated_at=changed.updated_at
                )
            event("tenant.change_status", tenant_id, tenant_id)
            return changed
