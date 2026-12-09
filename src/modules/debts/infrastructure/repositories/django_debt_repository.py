from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db import IntegrityError, transaction

from modules.debts.application.ports.debt_repository import DebtFilters, DebtPage
from modules.debts.domain.balance_version import DebtBalanceVersion
from modules.debts.domain.contract import technical_reference, validate_identity
from modules.debts.domain.debt import Debt, DebtStatus
from modules.debts.domain.exceptions import (
    ContractNotFoundError,
    DebtNotFoundError,
    DuplicateDebtError,
    FinancialRelationshipError,
    InvalidFinancialError,
    PortfolioNotFoundError,
)
from modules.debts.domain.monetary_amount import Currency, monetary_amount
from modules.debts.infrastructure.django import models
from modules.debts.infrastructure.repositories.django_portfolio_repository import (
    DjangoPortfolioRepository,
)
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.application.tenant_context import TenantContext, require_context
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation


def entity(row: models.Debt) -> Debt:
    return Debt(
        row.id,
        row.tenant_id,
        row.creditor_id,
        row.contract_id,
        row.portfolio_id,
        row.external_reference,
        row.original_amount,
        row.outstanding_amount,
        Currency(row.currency),
        row.due_date,
        DebtStatus(row.status),
        row.balance_version,
        row.created_at,
        row.updated_at,
    )


def scope(context: TenantContext):
    require_context(context)
    return models.Debt.objects.filter(tenant_id=context.tenant_id)


class DjangoDebtRepository:
    """Trusted adapter; HTTP must retain authorized_operation through commit.
    Locks: Tenant -> User -> Membership -> Creditor -> Portfolio -> Contract.
    Preliminary contract lookup is scoped and happens under the Tenant lock.
    No public operation permits a debt without its initial snapshot.
    """

    def create_with_initial_version(
        self,
        context: TenantContext,
        contract_id: UUID,
        portfolio_id: UUID,
        external_reference: str,
        original_amount: Decimal,
        outstanding_amount: Decimal,
        currency: Currency,
        due_date: date,
    ) -> Debt:
        require_context(context)
        validate_identity(contract_id, portfolio_id)
        external_reference = technical_reference(external_reference)
        original_amount = monetary_amount(original_amount, positive=True)
        outstanding_amount = monetary_amount(outstanding_amount, positive=True)
        if not isinstance(currency, Currency) or type(due_date) is not date:
            raise InvalidFinancialError("Invalid debt attributes")
        parents = DjangoPortfolioRepository()
        try:
            with transaction.atomic():
                parents._lock_tenant(context)
                creditor_id = (
                    models.Contract.objects.filter(tenant_id=context.tenant_id, pk=contract_id)
                    .values_list("creditor_id", flat=True)
                    .first()
                )
                if creditor_id is None:
                    raise ContractNotFoundError("Contract not found")
                creditor = parents._lock_creditor(context, creditor_id)
                portfolio = (
                    models.Portfolio.objects.select_for_update()
                    .filter(tenant_id=context.tenant_id, pk=portfolio_id)
                    .first()
                )
                if portfolio is None:
                    raise PortfolioNotFoundError("Portfolio not found")
                contract = (
                    models.Contract.objects.select_for_update()
                    .filter(tenant_id=context.tenant_id, pk=contract_id, creditor_id=creditor_id)
                    .first()
                )
                if contract is None:
                    raise ContractNotFoundError("Contract not found")
                # Do not reveal incompatibility until both resource scopes are proven.
                if portfolio.creditor_id != creditor_id or portfolio.status != "ACTIVE":
                    raise FinancialRelationshipError("Resources incompatible or inactive")
                parents._active_creditor(creditor)
                debt = Debt.create(
                    context.tenant_id,
                    creditor_id,
                    contract_id,
                    portfolio_id,
                    external_reference,
                    original_amount,
                    outstanding_amount,
                    currency,
                    due_date,
                )
                snapshot = DebtBalanceVersion.initial(debt, context.actor_id)
                models.Debt.objects.create(
                    **{name: getattr(debt, name) for name in debt.__dataclass_fields__}
                )
                models.DebtBalanceVersion.objects.create(
                    **{name: getattr(snapshot, name) for name in snapshot.__dataclass_fields__}
                )
                security_event(
                    "debt.create",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=debt.id,
                    mandatory=True,
                )
        except IntegrityError as exc:
            if is_unique_violation(
                exc,
                "debt_reference_unique",
                "debts_debt.tenant_id, debts_debt.creditor_id, debts_debt.external_reference",
            ):
                raise DuplicateDebtError("Debt already exists for creditor") from None
            raise
        return debt

    def get_by_id(self, context: TenantContext, debt_id: UUID) -> Debt:
        require_context(context)
        if not isinstance(debt_id, UUID):
            raise DebtNotFoundError("Debt not found")
        DjangoPortfolioRepository()._ensure_active(context)
        try:
            return entity(scope(context).get(pk=debt_id))
        except models.Debt.DoesNotExist:
            raise DebtNotFoundError("Debt not found") from None

    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Debt:
        require_context(context)
        validate_identity(creditor_id)
        normalized = technical_reference(external_reference)
        DjangoPortfolioRepository()._ensure_active(context)
        try:
            return entity(
                scope(context).get(creditor_id=creditor_id, external_reference=normalized)
            )
        except models.Debt.DoesNotExist:
            raise DebtNotFoundError("Debt not found") from None

    def list_page(
        self, context: TenantContext, filters: DebtFilters, offset: int, limit: int
    ) -> DebtPage:
        require_context(context)
        filters.__post_init__()
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise InvalidFinancialError("Invalid pagination")
        DjangoPortfolioRepository()._ensure_active(context)
        rows = scope(context).order_by("created_at", "id")
        for name in ("creditor_id", "contract_id", "portfolio_id", "status"):
            if (value := getattr(filters, name)) is not None:
                rows = rows.filter(**{name: value})
        if filters.customer_id is not None:
            rows = rows.filter(
                contract__tenant_id=context.tenant_id, contract__customer_id=filters.customer_id
            )
        if filters.due_date_from is not None:
            rows = rows.filter(due_date__gte=filters.due_date_from)
        if filters.due_date_to is not None:
            rows = rows.filter(due_date__lte=filters.due_date_to)
        return DebtPage(
            tuple(entity(row) for row in rows[offset : offset + limit]), rows.count(), offset, limit
        )
