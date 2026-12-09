from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from .contract import technical_reference, validate_identity, validate_timestamp
from .debt import Debt, DebtStatus, validate_balance
from .exceptions import InvalidFinancialError
from .monetary_amount import Currency


class BalanceSource(StrEnum):
    INITIAL_REGISTRATION = "INITIAL_REGISTRATION"


@dataclass(frozen=True, slots=True)
class DebtBalanceVersion:
    id: UUID
    tenant_id: UUID
    debt_id: UUID
    version: int
    outstanding_amount: Decimal = field(repr=False)
    currency: Currency
    status: DebtStatus
    occurred_at: datetime
    source: BalanceSource
    actor_id: int | None = None
    external_update_reference: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        validate_identity(self.id, self.tenant_id, self.debt_id)
        validate_timestamp(self.occurred_at)
        if type(self.version) is not int or self.version < 1:
            raise InvalidFinancialError("Positive version required")
        if not isinstance(self.source, BalanceSource):
            raise InvalidFinancialError("Invalid balance source")
        if self.actor_id is not None and (type(self.actor_id) is not int or self.actor_id < 1):
            raise InvalidFinancialError("Invalid actor")
        object.__setattr__(
            self,
            "outstanding_amount",
            validate_balance(self.outstanding_amount, self.currency, self.status),
        )
        if self.external_update_reference is not None:
            object.__setattr__(
                self,
                "external_update_reference",
                technical_reference(self.external_update_reference),
            )

    @classmethod
    def initial(cls, debt: Debt, actor_id: int | None) -> "DebtBalanceVersion":
        debt.__post_init__()
        if debt.balance_version != 1 or debt.status != DebtStatus.OPEN:
            raise InvalidFinancialError("Initial OPEN debt required")
        return cls(
            uuid4(),
            debt.tenant_id,
            debt.id,
            1,
            debt.outstanding_amount,
            debt.currency,
            debt.status,
            debt.created_at,
            BalanceSource.INITIAL_REGISTRATION,
            actor_id,
        )
