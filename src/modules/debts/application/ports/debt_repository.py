from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from modules.debts.domain.debt import Debt, DebtStatus
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.debts.domain.monetary_amount import Currency
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class DebtFilters:
    creditor_id: UUID | None = None
    customer_id: UUID | None = None
    contract_id: UUID | None = None
    portfolio_id: UUID | None = None
    status: DebtStatus | None = None
    due_date_from: date | None = None
    due_date_to: date | None = None

    def __post_init__(self) -> None:
        if self.creditor_id is not None and not isinstance(self.creditor_id, UUID):
            raise InvalidFinancialError("Invalid filter")
        if self.customer_id is not None and not isinstance(self.customer_id, UUID):
            raise InvalidFinancialError("Invalid filter")
        if self.contract_id is not None and not isinstance(self.contract_id, UUID):
            raise InvalidFinancialError("Invalid filter")
        if self.portfolio_id is not None and not isinstance(self.portfolio_id, UUID):
            raise InvalidFinancialError("Invalid filter")
        if self.status is not None and not isinstance(self.status, DebtStatus):
            raise InvalidFinancialError("Invalid filter")
        if self.due_date_from is not None and type(self.due_date_from) is not date:
            raise InvalidFinancialError("Invalid filter")
        if self.due_date_to is not None and type(self.due_date_to) is not date:
            raise InvalidFinancialError("Invalid filter")
        if self.due_date_from and self.due_date_to and self.due_date_from > self.due_date_to:
            raise InvalidFinancialError("Invalid date interval")


@dataclass(frozen=True, slots=True)
class DebtPage:
    results: tuple[Debt, ...]
    count: int
    offset: int
    limit: int


class DebtRepository(Protocol):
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
    ) -> Debt: ...
    def get_by_id(self, context: TenantContext, debt_id: UUID) -> Debt: ...
    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Debt: ...
    def list_page(
        self, context: TenantContext, filters: DebtFilters, offset: int, limit: int
    ) -> DebtPage: ...
