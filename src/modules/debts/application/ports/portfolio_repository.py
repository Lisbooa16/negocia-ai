from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from modules.debts.domain.exceptions import InvalidPortfolioError
from modules.debts.domain.portfolio import Portfolio, PortfolioStatus
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class PortfolioFilters:
    creditor_id: UUID | None = None
    status: PortfolioStatus | None = None

    def __post_init__(self) -> None:
        if self.creditor_id is not None and not isinstance(self.creditor_id, UUID):
            raise InvalidPortfolioError("Invalid creditor filter")
        if self.status is not None and not isinstance(self.status, PortfolioStatus):
            raise InvalidPortfolioError("Invalid status filter")


@dataclass(frozen=True, slots=True)
class PortfolioPage:
    results: tuple[Portfolio, ...]
    count: int
    offset: int
    limit: int


class PortfolioRepository(Protocol):
    def create(self, context: TenantContext, portfolio: Portfolio) -> Portfolio: ...
    def get_by_id(self, context: TenantContext, portfolio_id: UUID) -> Portfolio: ...
    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Portfolio: ...
    def list_page(
        self, context: TenantContext, filters: PortfolioFilters, offset: int, limit: int
    ) -> PortfolioPage: ...
    def update(
        self,
        context: TenantContext,
        portfolio_id: UUID,
        name: str | None,
        status: PortfolioStatus | None,
    ) -> Portfolio: ...
