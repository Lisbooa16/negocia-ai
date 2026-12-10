from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from modules.debts.domain.balance_update import BalanceUpdateCommand, BalanceUpdateResult
from modules.debts.domain.balance_version import DebtBalanceVersion
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class BalanceVersionPage:
    results: tuple[DebtBalanceVersion, ...]
    count: int
    offset: int
    limit: int


class BalanceRepository(Protocol):
    def apply_update(
        self, context: TenantContext, debt_id: UUID, command: BalanceUpdateCommand
    ) -> BalanceUpdateResult: ...

    def list_versions(
        self, context: TenantContext, debt_id: UUID, offset: int, limit: int
    ) -> BalanceVersionPage: ...
