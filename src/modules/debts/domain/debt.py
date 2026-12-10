from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from .contract import technical_reference, validate_identity, validate_timestamp
from .exceptions import InvalidFinancialError
from .monetary_amount import Currency, monetary_amount


class DebtStatus(StrEnum):
    OPEN = "OPEN"
    SETTLED = "SETTLED"
    CANCELLED = "CANCELLED"


def validate_balance(amount: Decimal, currency: Currency, status: DebtStatus) -> Decimal:
    if not isinstance(currency, Currency) or not isinstance(status, DebtStatus):
        raise InvalidFinancialError("Invalid financial catalog")
    result = monetary_amount(amount, positive=status == DebtStatus.OPEN)
    if status == DebtStatus.SETTLED and result != 0:
        raise InvalidFinancialError("Settled balance must be zero")
    return result


@dataclass(frozen=True, slots=True)
class Debt:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    contract_id: UUID
    portfolio_id: UUID
    external_reference: str = field(repr=False)
    original_amount: Decimal = field(repr=False)
    outstanding_amount: Decimal = field(repr=False)
    currency: Currency
    due_date: date
    status: DebtStatus
    balance_version: int
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        validate_identity(
            self.id, self.tenant_id, self.creditor_id, self.contract_id, self.portfolio_id
        )
        validate_timestamp(self.created_at)
        validate_timestamp(self.updated_at)
        if self.updated_at < self.created_at or type(self.due_date) is not date:
            raise InvalidFinancialError("Invalid financial dates")
        if type(self.balance_version) is not int or not 1 <= self.balance_version <= 2**63 - 1:
            raise InvalidFinancialError("Positive version required")
        object.__setattr__(self, "external_reference", technical_reference(self.external_reference))
        object.__setattr__(
            self, "original_amount", monetary_amount(self.original_amount, positive=True)
        )
        object.__setattr__(
            self,
            "outstanding_amount",
            validate_balance(self.outstanding_amount, self.currency, self.status),
        )

    @classmethod
    def create(
        cls,
        tenant_id: UUID,
        creditor_id: UUID,
        contract_id: UUID,
        portfolio_id: UUID,
        external_reference: str,
        original_amount: Decimal,
        outstanding_amount: Decimal,
        currency: Currency,
        due_date: date,
    ) -> "Debt":
        now = datetime.now(UTC)
        return cls(
            uuid4(),
            tenant_id,
            creditor_id,
            contract_id,
            portfolio_id,
            external_reference,
            original_amount,
            outstanding_amount,
            currency,
            due_date,
            DebtStatus.OPEN,
            1,
            now,
            now,
        )
