from uuid import UUID

from django.db import IntegrityError, transaction

from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.entities import Creditor, normalize_reference
from modules.tenancy.domain.enums import CreditorStatus
from modules.tenancy.domain.exceptions import (
    CreditorNotFoundError,
    DuplicateReferenceError,
    InvalidAttributesError,
    TenantNotFoundError,
    TenantScopeViolationError,
)
from modules.tenancy.infrastructure.audit import event
from modules.tenancy.infrastructure.django import models

from .django_tenant_repository import DjangoTenantRepository
from .integrity import is_unique_violation
from .mapping import creditor_entity, tenant_entity
from .tenant_scope import creditor_scope


class DjangoCreditorRepository:
    def _ensure_active(self, context: TenantContext) -> None:
        require_context(context)
        DjangoTenantRepository().get_by_id(context.tenant_id).ensure_active()

    def _lock_active_tenant(self, tenant_id: UUID) -> None:
        try:
            tenant = models.Tenant.objects.select_for_update().get(pk=tenant_id)
        except models.Tenant.DoesNotExist as exc:
            raise TenantNotFoundError("Tenant not found") from exc
        tenant_entity(tenant).ensure_active()

    def create(self, context: TenantContext, creditor: Creditor) -> Creditor:
        require_context(context)
        if creditor.tenant_id != context.tenant_id:
            raise TenantScopeViolationError("Resource does not belong to the operation scope")
        creditor.__post_init__()
        try:
            with transaction.atomic():
                self._lock_active_tenant(context.tenant_id)
                models.Creditor.objects.create(
                    id=creditor.id,
                    tenant_id=context.tenant_id,
                    external_reference=creditor.external_reference,
                    legal_name=creditor.legal_name,
                    display_name=creditor.display_name,
                    status=creditor.status,
                    created_at=creditor.created_at,
                    updated_at=creditor.updated_at,
                )
                event("creditor.create", creditor.tenant_id, creditor.id, actor_id=context.actor_id)
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "tenancy_creditor_reference_unique",
                "tenancy_creditor.tenant_id, tenancy_creditor.external_reference",
            ):
                raise DuplicateReferenceError(
                    "External reference already exists in tenant"
                ) from exc
            raise
        return creditor

    def get_by_id(self, context: TenantContext, creditor_id: UUID) -> Creditor:
        self._ensure_active(context)
        try:
            return creditor_entity(creditor_scope(context).get(pk=creditor_id))
        except models.Creditor.DoesNotExist as exc:
            raise CreditorNotFoundError("Creditor not found") from exc

    def get_by_external_reference(self, context: TenantContext, reference: str) -> Creditor:
        self._ensure_active(context)
        try:
            return creditor_entity(
                creditor_scope(context).get(external_reference=normalize_reference(reference))
            )
        except models.Creditor.DoesNotExist as exc:
            raise CreditorNotFoundError("Creditor not found") from exc

    def list_by_tenant(
        self, context: TenantContext, status: CreditorStatus | None = None
    ) -> list[Creditor]:
        self._ensure_active(context)
        rows = creditor_scope(context)
        if status is not None:
            rows = rows.filter(status=CreditorStatus(status))
        return [creditor_entity(row) for row in rows.order_by("external_reference", "id")]

    def update_status(
        self, context: TenantContext, creditor_id: UUID, status: CreditorStatus
    ) -> Creditor:
        require_context(context)
        try:
            status = CreditorStatus(status)
        except ValueError as exc:
            raise InvalidAttributesError("Invalid creditor status") from exc
        with transaction.atomic():
            self._lock_active_tenant(context.tenant_id)
            current = self.get_by_id(context, creditor_id)
            changed = current.change_status(status)
            if changed is not current:
                creditor_scope(context).filter(pk=creditor_id).update(
                    status=changed.status, updated_at=changed.updated_at
                )
                event(
                    "creditor.change_status",
                    context.tenant_id,
                    creditor_id,
                    actor_id=context.actor_id,
                )
            return changed

    def list_page(
        self,
        context: TenantContext,
        status: CreditorStatus | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Creditor], int]:
        self._ensure_active(context)
        if offset < 0 or not 1 <= limit <= 100:
            raise InvalidAttributesError("Invalid pagination")
        rows = creditor_scope(context)
        if status is not None:
            rows = rows.filter(status=CreditorStatus(status))
        count = rows.count()
        return (
            [
                creditor_entity(row)
                for row in rows.order_by("external_reference", "id")[offset : offset + limit]
            ],
            count,
        )

    def update(
        self,
        context: TenantContext,
        creditor_id: UUID,
        *,
        legal_name: str | None = None,
        display_name: str | None = None,
        status: CreditorStatus | None = None,
    ) -> Creditor:
        require_context(context)
        with transaction.atomic():
            self._lock_active_tenant(context.tenant_id)
            try:
                current = creditor_entity(
                    creditor_scope(context).select_for_update().get(pk=creditor_id)
                )
            except models.Creditor.DoesNotExist as exc:
                raise CreditorNotFoundError("Creditor not found") from exc
            changed = current.update(
                legal_name=legal_name, display_name=display_name, status=status
            )
            if changed is not current:
                creditor_scope(context).filter(pk=creditor_id).update(
                    legal_name=changed.legal_name,
                    display_name=changed.display_name,
                    status=changed.status,
                    updated_at=changed.updated_at,
                )
                event("creditor.update", context.tenant_id, creditor_id, actor_id=context.actor_id)
            return changed
