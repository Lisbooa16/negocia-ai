from uuid import UUID

from django.db import IntegrityError, transaction

from modules.debts.application.ports.customer_repository import CustomerPage
from modules.debts.application.use_cases.list_customers import validate_page
from modules.debts.domain.customer import Customer
from modules.debts.domain.exceptions import CustomerNotFoundError, DuplicateCustomerError
from modules.debts.infrastructure.django import models
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import verify_key
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.exceptions import TenantScopeViolationError
from modules.tenancy.infrastructure.django.models import Tenant
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation
from modules.tenancy.infrastructure.repositories.mapping import tenant_entity


def entity(row: models.Customer) -> Customer:
    return Customer(
        row.id,
        row.tenant_id,
        row.full_name,
        row.cpf_fingerprint,
        row.cpf_key_version,
        row.created_at,
        row.updated_at,
    )


def scope(context: TenantContext):
    require_context(context)
    return models.Customer.objects.filter(tenant_id=context.tenant_id)


class DjangoCustomerRepository:
    """Trusted application adapter, not an authentication/role authorization boundary.

    HTTP callers must enter authorized_operation and keep its write transaction
    open through the mutation. Operational callers must establish authorization
    explicitly before constructing TenantContext. require_context validates scope
    shape; construction alone never proves actor permissions.
    """

    def _ensure_active(self, context: TenantContext) -> None:
        require_context(context)
        DjangoTenantRepository().get_by_id(context.tenant_id).ensure_active()

    def _lock_tenant(self, context: TenantContext) -> None:
        require_context(context)
        tenant_entity(Tenant.objects.select_for_update().get(pk=context.tenant_id)).ensure_active()

    def create(self, context: TenantContext, customer: Customer) -> Customer:
        require_context(context)
        if customer.tenant_id != context.tenant_id:
            raise TenantScopeViolationError("Resource does not belong to the operation scope")
        customer.__post_init__()
        try:
            with transaction.atomic():
                self._lock_tenant(context)
                _, version = verify_key()
                if customer.cpf_key_version != version:
                    from modules.debts.domain.exceptions import CustomerKeyUnavailableError

                    raise CustomerKeyUnavailableError("Customer identity configuration unavailable")
                models.Customer.objects.create(
                    id=customer.id,
                    tenant_id=context.tenant_id,
                    full_name=customer.full_name,
                    cpf_fingerprint=customer.cpf_fingerprint,
                    cpf_key_version=customer.cpf_key_version,
                    created_at=customer.created_at,
                    updated_at=customer.updated_at,
                )
                security_event(
                    "customer.create",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=customer.id,
                    mandatory=True,
                )
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "customer_tenant_cpf_unique",
                "debts_customer.tenant_id, debts_customer.cpf_fingerprint",
            ):
                raise DuplicateCustomerError("Customer already exists in tenant") from None
            raise
        return customer

    def get_by_id(self, context: TenantContext, customer_id: UUID) -> Customer:
        self._ensure_active(context)
        try:
            return entity(scope(context).get(pk=customer_id))
        except models.Customer.DoesNotExist:
            raise CustomerNotFoundError("Customer not found") from None

    def get_by_fingerprint(self, context: TenantContext, fingerprint: str) -> Customer:
        self._ensure_active(context)
        verify_key()
        try:
            return entity(scope(context).get(cpf_fingerprint=fingerprint))
        except models.Customer.DoesNotExist:
            raise CustomerNotFoundError("Customer not found") from None

    def list_page(self, context: TenantContext, offset: int, limit: int) -> CustomerPage:
        require_context(context)
        validate_page(offset, limit)
        self._ensure_active(context)
        rows = scope(context).order_by("created_at", "id")
        count = rows.count()
        return CustomerPage(
            tuple(entity(row) for row in rows[offset : offset + limit]), count, offset, limit
        )

    def update_name(self, context: TenantContext, customer_id: UUID, full_name: str) -> Customer:
        require_context(context)
        with transaction.atomic():
            self._lock_tenant(context)
            try:
                current = entity(scope(context).select_for_update().get(pk=customer_id))
            except models.Customer.DoesNotExist:
                raise CustomerNotFoundError("Customer not found") from None
            changed = current.rename(full_name)
            if changed is not current:
                scope(context).filter(pk=customer_id).update(
                    full_name=changed.full_name, updated_at=changed.updated_at
                )
                security_event(
                    "customer.update",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=customer_id,
                    mandatory=True,
                )
            return changed
