from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from modules.debts.domain.contract import Contract
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class ContractFilters:
    creditor_id: UUID | None = None
    customer_id: UUID | None = None

    def __post_init__(self) -> None:
        if self.creditor_id is not None and not isinstance(self.creditor_id, UUID):
            raise InvalidFinancialError("Invalid filter")
        if self.customer_id is not None and not isinstance(self.customer_id, UUID):
            raise InvalidFinancialError("Invalid filter")


@dataclass(frozen=True, slots=True)
class ContractPage:
    results: tuple[Contract, ...]
    count: int
    offset: int
    limit: int


class ContractRepository(Protocol):
    def create(self, context: TenantContext, contract: Contract) -> Contract: ...
    def get_by_id(self, context: TenantContext, contract_id: UUID) -> Contract: ...
    def get_by_external_reference(
        self, context: TenantContext, creditor_id: UUID, external_reference: str
    ) -> Contract: ...
    def list_page(
        self, context: TenantContext, filters: ContractFilters, offset: int, limit: int
    ) -> ContractPage: ...
