from uuid import UUID

from modules.debts.application.ports.customer_repository import CustomerRepository
from modules.debts.domain.customer import Customer, normalize_name
from modules.tenancy.application.tenant_context import TenantContext, require_context


class UpdateCustomer:
    def __init__(self, customers: CustomerRepository) -> None:
        self.customers = customers

    def execute(self, context: TenantContext, customer_id: UUID, full_name: str) -> Customer:
        require_context(context)
        return self.customers.update_name(context, customer_id, normalize_name(full_name))
