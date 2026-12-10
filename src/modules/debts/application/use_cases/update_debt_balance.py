from uuid import UUID

from modules.debts.application.ports.balance_repository import BalanceRepository
from modules.debts.domain.balance_update import BalanceUpdateCommand, BalanceUpdateResult
from modules.debts.domain.contract import validate_identity
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.tenancy.application.tenant_context import TenantContext, require_context


class UpdateDebtBalance:
    def __init__(self, repository: BalanceRepository) -> None:
        self.repository = repository

    def execute(
        self, context: TenantContext, debt_id: UUID, command: BalanceUpdateCommand
    ) -> BalanceUpdateResult:
        require_context(context)
        validate_identity(debt_id)
        if not isinstance(command, BalanceUpdateCommand) or context.actor_id is None:
            raise InvalidFinancialError("Administrative command required")
        command.__post_init__()
        return self.repository.apply_update(context, debt_id, command)
