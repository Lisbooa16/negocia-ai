from uuid import UUID

from django.db import IntegrityError, transaction

from modules.debts.application.ports.portfolio_repository import PortfolioFilters, PortfolioPage
from modules.debts.application.use_cases.list_portfolios import validate_page
from modules.debts.domain.exceptions import (
    DuplicatePortfolioError,
    InactivePortfolioCreditorError,
    InvalidPortfolioError,
    PortfolioNotFoundError,
)
from modules.debts.domain.portfolio import Portfolio, PortfolioStatus, reference
from modules.debts.infrastructure.django import models
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.domain.exceptions import CreditorNotFoundError, TenantScopeViolationError
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation
from modules.tenancy.infrastructure.repositories.mapping import tenant_entity


def entity(row: models.Portfolio) -> Portfolio:
    return Portfolio(
        row.id,
        row.tenant_id,
        row.creditor_id,
        row.external_reference,
        row.name,
        PortfolioStatus(row.status),
        row.created_at,
        row.updated_at,
    )


def scope(context: TenantContext):
    require_context(context)
    return models.Portfolio.objects.filter(tenant_id=context.tenant_id)


def resource_id(value: UUID) -> None:
    if not isinstance(value, UUID):
        raise PortfolioNotFoundError("Portfolio not found")


class DjangoPortfolioRepository:
    """Trusted adapter, not an authentication boundary. HTTP mutations must keep
    authorized_operation open for locked authorization through commit.
    Operational callers must establish authorization before constructing context.
    Lock order: Tenant -> User -> Membership -> Creditor -> Portfolio.
    """

    def _ensure_active(self, context: TenantContext) -> None:
        require_context(context)
        DjangoTenantRepository().get_by_id(context.tenant_id).ensure_active()

    def _lock_tenant(self, context: TenantContext) -> None:
        require_context(context)
        tenant_entity(Tenant.objects.select_for_update().get(pk=context.tenant_id)).ensure_active()

    def _lock_creditor(self, context: TenantContext, creditor_id: UUID) -> Creditor:
        try:
            return Creditor.objects.select_for_update().get(
                pk=creditor_id, tenant_id=context.tenant_id
            )
        except Creditor.DoesNotExist:
            raise CreditorNotFoundError("Creditor not found") from None

    @staticmethod
    def _active_creditor(creditor: Creditor) -> None:
        if creditor.status != "ACTIVE":
            raise InactivePortfolioCreditorError("Creditor is inactive")

    def create(self, context: TenantContext, portfolio: Portfolio) -> Portfolio:
        require_context(context)
        if portfolio.tenant_id != context.tenant_id:
            raise TenantScopeViolationError("Resource does not belong to the operation scope")
        portfolio.__post_init__()
        if portfolio.status != PortfolioStatus.ACTIVE:
            raise InvalidPortfolioError("New portfolio must be active")
        try:
            with transaction.atomic():
                self._lock_tenant(context)
                self._active_creditor(self._lock_creditor(context, portfolio.creditor_id))
                models.Portfolio.objects.create(
                    id=portfolio.id,
                    tenant_id=context.tenant_id,
                    creditor_id=portfolio.creditor_id,
                    external_reference=portfolio.external_reference,
                    name=portfolio.name,
                    status=portfolio.status,
                    created_at=portfolio.created_at,
                    updated_at=portfolio.updated_at,
                )
                security_event(
                    "portfolio.create",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=portfolio.id,
                    mandatory=True,
                )
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "portfolio_reference_unique",
                "debts_portfolio.tenant_id, debts_portfolio.creditor_id, debts_portfolio.external_reference",
            ):
                raise DuplicatePortfolioError("Portfolio already exists for creditor") from None
            raise
        return portfolio

    def get_by_id(self, context: TenantContext, portfolio_id: UUID) -> Portfolio:
        self._ensure_active(context)
        resource_id(portfolio_id)
        try:
            return entity(scope(context).get(pk=portfolio_id))
        except models.Portfolio.DoesNotExist:
            raise PortfolioNotFoundError("Portfolio not found") from None

    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Portfolio:
        self._ensure_active(context)
        resource_id(creditor_id)
        normalized = reference(external_reference)
        try:
            return entity(
                scope(context).get(creditor_id=creditor_id, external_reference=normalized)
            )
        except models.Portfolio.DoesNotExist:
            raise PortfolioNotFoundError("Portfolio not found") from None

    def list_page(
        self, context: TenantContext, filters: PortfolioFilters, offset: int, limit: int
    ) -> PortfolioPage:
        self._ensure_active(context)
        filters.__post_init__()
        validate_page(offset, limit)
        rows = scope(context).order_by("created_at", "id")
        if filters.creditor_id is not None:
            rows = rows.filter(creditor_id=filters.creditor_id)
        if filters.status is not None:
            rows = rows.filter(status=filters.status)
        count = rows.count()
        return PortfolioPage(
            tuple(entity(row) for row in rows[offset : offset + limit]), count, offset, limit
        )

    def update(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        name: str | None,
        status: PortfolioStatus | None,
    ) -> Portfolio:
        require_context(context)
        resource_id(portfolio_id)
        if name is None and status is None:
            raise InvalidPortfolioError("Empty update")
        with transaction.atomic():
            self._lock_tenant(context)
            # Discover parent only in authorized scope, with Tenant already locked.
            creditor_id = (
                scope(context).filter(pk=portfolio_id).values_list("creditor_id", flat=True).first()
            )
            if creditor_id is None:
                raise PortfolioNotFoundError("Portfolio not found")
            creditor = self._lock_creditor(context, creditor_id)
            try:
                current = entity(
                    scope(context).select_for_update().get(pk=portfolio_id, creditor_id=creditor_id)
                )
            except models.Portfolio.DoesNotExist:
                raise PortfolioNotFoundError("Portfolio not found") from None
            changed = current.update(name=name, status=status)
            if (
                current.status != PortfolioStatus.ACTIVE
                and changed.status == PortfolioStatus.ACTIVE
            ):
                self._active_creditor(creditor)
            if changed is not current:
                scope(context).filter(pk=portfolio_id).update(
                    name=changed.name, status=changed.status, updated_at=changed.updated_at
                )
                security_event(
                    "portfolio.update",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=portfolio_id,
                    mandatory=True,
                )
            return changed
