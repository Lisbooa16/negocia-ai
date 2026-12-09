from uuid import UUID

from django.db import IntegrityError, transaction

from modules.debts.application.ports.contract_repository import ContractFilters, ContractPage
from modules.debts.domain.contract import Contract, technical_reference, validate_identity
from modules.debts.domain.exceptions import (
    ContractNotFoundError,
    CustomerNotFoundError,
    DuplicateContractError,
    InvalidFinancialError,
)
from modules.debts.infrastructure.django import models
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.exceptions import TenantScopeViolationError
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation


def entity(row: models.Contract) -> Contract:
    return Contract(
        row.id,
        row.tenant_id,
        row.creditor_id,
        row.customer_id,
        row.external_reference,
        row.created_at,
        row.updated_at,
    )


def scope(context: TenantContext):
    require_context(context)
    return models.Contract.objects.filter(tenant_id=context.tenant_id)


class DjangoContractRepository:
    """Trusted adapter; callers establish authorization, HTTP keeps authorized_operation
    open through commit. Locks: Tenant -> User -> Membership -> Creditor -> Customer.
    """

    def create(self, context: TenantContext, contract: Contract) -> Contract:
        require_context(context)
        contract.__post_init__()
        if contract.tenant_id != context.tenant_id:
            raise TenantScopeViolationError("Resource does not belong to operation scope")
        parents = DjangoPortfolioRepository()
        try:
            with transaction.atomic():
                parents._lock_tenant(context)
                creditor = parents._lock_creditor(context, contract.creditor_id)
                if (
                    not models.Customer.objects.select_for_update()
                    .filter(tenant_id=context.tenant_id, pk=contract.customer_id)
                    .exists()
                ):
                    raise CustomerNotFoundError("Customer not found")
                parents._active_creditor(creditor)
                models.Contract.objects.create(
                    id=contract.id,
                    tenant_id=context.tenant_id,
                    creditor_id=contract.creditor_id,
                    customer_id=contract.customer_id,
                    external_reference=contract.external_reference,
                    created_at=contract.created_at,
                    updated_at=contract.updated_at,
                )
                security_event(
                    "contract.create",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=contract.id,
                    mandatory=True,
                )
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "contract_reference_unique",
                "debts_contract.tenant_id, debts_contract.creditor_id, debts_contract.external_reference",
            ):
                raise DuplicateContractError("Contract already exists for creditor") from None
            raise
        return contract

    def get_by_id(self, context: TenantContext, contract_id: UUID) -> Contract:
        require_context(context)
        if not isinstance(contract_id, UUID):
            raise ContractNotFoundError("Contract not found")
        DjangoPortfolioRepository()._ensure_active(context)
        try:
            return entity(scope(context).get(pk=contract_id))
        except models.Contract.DoesNotExist:
            raise ContractNotFoundError("Contract not found") from None

    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Contract:
        require_context(context)
        validate_identity(creditor_id)
        normalized = technical_reference(external_reference)
        DjangoPortfolioRepository()._ensure_active(context)
        try:
            return entity(
                scope(context).get(creditor_id=creditor_id, external_reference=normalized)
            )
        except models.Contract.DoesNotExist:
            raise ContractNotFoundError("Contract not found") from None

    def list_page(
        self, context: TenantContext, filters: ContractFilters, offset: int, limit: int
    ) -> ContractPage:
        require_context(context)
        filters.__post_init__()
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        DjangoPortfolioRepository()._ensure_active(context)
        rows = scope(context).order_by("created_at", "id")
        if filters.creditor_id is not None:
            rows = rows.filter(creditor_id=filters.creditor_id)
        if filters.customer_id is not None:
            rows = rows.filter(customer_id=filters.customer_id)
        return ContractPage(
            tuple(entity(row) for row in rows[offset : offset + limit]), rows.count(), offset, limit
        )
