from uuid import UUID

from django.db import IntegrityError, transaction

from modules.tenancy.domain.entities import Creditor, normalize_reference
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    TenantNotFoundError,
)
from modules.tenancy.infrastructure.audit import event
from modules.tenancy.infrastructure.django import models

from .integrity import is_unique_violation
from .mapping import creditor_entity, tenant_entity


class DjangoCreditorRepository:
    def _lock_active_tenant(self, tenant_id: UUID) -> None:
        try:
            tenant = models.Tenant.objects.select_for_update().get(pk=tenant_id)
        except models.Tenant.DoesNotExist as exc:
            raise TenantNotFoundError("Tenant not found") from exc
        tenant_entity(tenant).ensure_active()

    def create(self, creditor: Creditor) -> Creditor:
        try:
            with transaction.atomic():
                self._lock_active_tenant(creditor.tenant_id)
                models.Creditor.objects.create(
                    id=creditor.id,
                    tenant_id=creditor.tenant_id,
                    external_reference=creditor.external_reference,
                    legal_name=creditor.legal_name,
                    display_name=creditor.display_name,
                    status=creditor.status,
                    created_at=creditor.created_at,
                    updated_at=creditor.updated_at,
                )
                event("creditor.create", creditor.tenant_id, creditor.id)
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "tenancy_creditor_reference_unique",
                "tenancy_creditor.tenant_id, tenancy_creditor.external_reference",
            ):
                event("creditor.create", creditor.tenant_id, creditor.id, "duplicate")
                raise DuplicateReferenceError(
                    "External reference already exists in tenant"
                ) from exc
            raise
        return creditor

    def get_by_id(self, tenant_id: UUID, creditor_id: UUID) -> Creditor:
        try:
            return creditor_entity(models.Creditor.objects.get(tenant_id=tenant_id, pk=creditor_id))
        except models.Creditor.DoesNotExist as exc:
            raise CreditorNotFoundError("Creditor not found") from exc

    def get_by_external_reference(self, tenant_id: UUID, reference: str) -> Creditor:
        try:
            return creditor_entity(
                models.Creditor.objects.get(
                    tenant_id=tenant_id, external_reference=normalize_reference(reference)
                )
            )
        except models.Creditor.DoesNotExist as exc:
            raise CreditorNotFoundError("Creditor not found") from exc

    def list_by_tenant(
        self, tenant_id: UUID, status: CreditorStatus | None = None
    ) -> list[Creditor]:
        rows = models.Creditor.objects.filter(tenant_id=tenant_id)
        if status is not None:
            rows = rows.filter(status=CreditorStatus(status))
        return [creditor_entity(row) for row in rows.order_by("external_reference", "id")]

    def update_status(self, tenant_id: UUID, creditor_id: UUID, status: CreditorStatus) -> Creditor:
        with transaction.atomic():
            self._lock_active_tenant(tenant_id)
            current = self.get_by_id(tenant_id, creditor_id)
            changed = current.change_status(status)
            if changed is not current:
                models.Creditor.objects.filter(tenant_id=tenant_id, pk=creditor_id).update(
                    status=changed.status, updated_at=changed.updated_at
                )
            event("creditor.change_status", tenant_id, creditor_id)
            return changed
