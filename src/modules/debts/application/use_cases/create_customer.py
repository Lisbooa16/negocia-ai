from modules.debts.application.ports.cpf_fingerprinter import CPFFingerprinter
from modules.debts.application.ports.customer_repository import CustomerRepository
from modules.debts.domain.cpf import CPF
from modules.debts.domain.customer import Customer, normalize_name
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreateCustomer:
    def __init__(self, customers: CustomerRepository, fingerprinter: CPFFingerprinter) -> None:
        self.customers, self.fingerprinter = customers, fingerprinter

    def execute(self, context: TenantContext, full_name: str, cpf: str) -> Customer:
        require_context(context)
        name = normalize_name(full_name)
        fingerprint, version = self.fingerprinter.fingerprint(context, CPF.from_value(cpf))
        return self.customers.create(
            context, Customer.create(context.tenant_id, name, fingerprint, version)
        )
