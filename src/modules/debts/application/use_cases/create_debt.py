from datetime import date
from decimal import Decimal
from uuid import UUID

from modules.debts.application.ports.debt_repository import DebtRepository
from modules.debts.domain.contract import technical_reference, validate_identity
from modules.debts.domain.debt import Debt
from modules.debts.domain.exceptions import InvalidFinancialError
from modules.debts.domain.monetary_amount import Currency, monetary_amount
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreateDebt:
    def __init__(self, repository: DebtRepository) -> None:
        self.repository = repository

    def execute(
        self,
        context: TenantContext,
        contract_id: UUID,
        portfolio_id: UUID,
        external_reference: str,
        original_amount: Decimal,
        outstanding_amount: Decimal,
        currency: Currency,
        due_date: date,
    ) -> Debt:
        require_context(context)
        validate_identity(contract_id, portfolio_id)
        external_reference = technical_reference(external_reference)
        original_amount = monetary_amount(original_amount, positive=True)
        outstanding_amount = monetary_amount(outstanding_amount, positive=True)
        if not isinstance(currency, Currency) or type(due_date) is not date:
            raise InvalidFinancialError("Invalid debt attributes")
        return self.repository.create_with_initial_version(
            context,
            contract_id,
            portfolio_id,
            external_reference,
            original_amount,
            outstanding_amount,
            currency,
            due_date,
        )
