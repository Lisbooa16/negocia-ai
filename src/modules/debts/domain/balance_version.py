from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID, uuid4

from .contract import technical_reference, validate_identity, validate_timestamp
from .debt import Debt, DebtStatus, validate_balance
from .exceptions import InvalidFinancialError
from .monetary_amount import Currency


class BalanceSource(StrEnum):
    INITIAL_REGISTRATION = "INITIAL_REGISTRATION"
    MANUAL = "MANUAL"
    EXTERNAL = "EXTERNAL"


class BalanceReason(StrEnum):
    BALANCE_CORRECTION = "BALANCE_CORRECTION"
    CREDITOR_BALANCE_UPDATE = "CREDITOR_BALANCE_UPDATE"
    SETTLEMENT_CONFIRMED = "SETTLEMENT_CONFIRMED"
    CREDITOR_CANCELLATION = "CREDITOR_CANCELLATION"
    INVALID_DEBT = "INVALID_DEBT"


REASONS = MappingProxyType(
    {
        DebtStatus.OPEN: frozenset(
            {BalanceReason.BALANCE_CORRECTION, BalanceReason.CREDITOR_BALANCE_UPDATE}
        ),
        DebtStatus.SETTLED: frozenset({BalanceReason.SETTLEMENT_CONFIRMED}),
        DebtStatus.CANCELLED: frozenset(
            {BalanceReason.CREDITOR_CANCELLATION, BalanceReason.INVALID_DEBT}
        ),
    }
)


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
    previous_outstanding_amount: Decimal | None = field(default=None, repr=False)
    previous_status: DebtStatus | None = None
    reason_code: BalanceReason | None = None

    def __post_init__(self) -> None:
        validate_identity(self.id, self.tenant_id, self.debt_id)
        validate_timestamp(self.occurred_at)
        if type(self.version) is not int or not 1 <= self.version <= 2**63 - 1:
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
        if self.version == 1:
            if (
                self.status != DebtStatus.OPEN
                or self.source != BalanceSource.INITIAL_REGISTRATION
                or any(
                    value is not None
                    for value in (
                        self.previous_outstanding_amount,
                        self.previous_status,
                        self.reason_code,
                        self.external_update_reference,
                    )
                )
            ):
                raise InvalidFinancialError("Invalid initial snapshot")
        else:
            if (
                self.source == BalanceSource.INITIAL_REGISTRATION
                or self.previous_status != DebtStatus.OPEN
                or not isinstance(self.previous_status, DebtStatus)
                or not isinstance(self.reason_code, BalanceReason)
                or self.reason_code not in REASONS[self.status]
                or self.actor_id is None
                or self.external_update_reference is None
                or not isinstance(self.previous_outstanding_amount, Decimal)
            ):
                raise InvalidFinancialError("Invalid update snapshot")
            previous = validate_balance(
                self.previous_outstanding_amount, self.currency, self.previous_status
            )
            object.__setattr__(self, "previous_outstanding_amount", previous)
            if self.status == DebtStatus.CANCELLED and previous != self.outstanding_amount:
                raise InvalidFinancialError("Cancellation must preserve balance")
            if self.status == DebtStatus.OPEN and previous == self.outstanding_amount:
                raise InvalidFinancialError("Snapshot must represent a change")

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
