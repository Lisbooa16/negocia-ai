from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from modules.debts.domain.customer import Customer
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class CustomerPage:
    results: tuple[Customer, ...]
    count: int
    offset: int
    limit: int


class CustomerRepository(Protocol):
    def create(self, context: TenantContext, customer: Customer) -> Customer: ...
    def get_by_id(self, context: TenantContext, customer_id: UUID) -> Customer: ...
    def get_by_fingerprint(self, context: TenantContext, fingerprint: str) -> Customer: ...
    def list_page(self, context: TenantContext, offset: int, limit: int) -> CustomerPage: ...
    def update_name(
        self, context: TenantContext, customer_id: UUID, full_name: str
    ) -> Customer: ...
