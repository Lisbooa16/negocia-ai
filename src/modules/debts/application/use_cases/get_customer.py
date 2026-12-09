from uuid import UUID

from modules.debts.application.ports.customer_repository import CustomerRepository
from modules.debts.domain.customer import Customer
from modules.tenancy.application.tenant_context import TenantContext, require_context


class GetCustomer:
    def __init__(self, customers: CustomerRepository) -> None:
        self.customers = customers

    def execute(self, context: TenantContext, customer_id: UUID) -> Customer:
        require_context(context)
        return self.customers.get_by_id(context, customer_id)
