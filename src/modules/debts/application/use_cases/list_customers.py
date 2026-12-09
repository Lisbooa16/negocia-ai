from modules.debts.application.ports.customer_repository import CustomerPage, CustomerRepository
from modules.debts.domain.exceptions import InvalidCustomerError
from modules.tenancy.application.tenant_context import TenantContext, require_context


def validate_page(offset: int, limit: int) -> None:
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise InvalidCustomerError("Invalid pagination")


class ListCustomers:
    def __init__(self, customers: CustomerRepository) -> None:
        self.customers = customers

    def execute(self, context: TenantContext, offset: int = 0, limit: int = 20) -> CustomerPage:
        require_context(context)
        validate_page(offset, limit)
        return self.customers.list_page(context, offset, limit)
