from typing import Protocol

from modules.debts.domain.cpf import CPF
from modules.tenancy.application.tenant_context import TenantContext


class CPFFingerprinter(Protocol):
    def fingerprint(self, context: TenantContext, cpf: CPF) -> tuple[str, str]: ...
