from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from .balance_version import REASONS, BalanceReason, BalanceSource, DebtBalanceVersion
from .contract import technical_reference
from .debt import Debt, DebtStatus
from .exceptions import BalanceConflictError, InvalidFinancialError
from .monetary_amount import monetary_amount

MAX_VERSION = 2**63 - 1


@dataclass(frozen=True, slots=True)
class BalanceUpdateCommand:
    expected_version: int
    external_update_reference: str = field(repr=False)
    status: DebtStatus
    outstanding_amount: Decimal | None = field(repr=False)
    source: BalanceSource
    reason_code: BalanceReason

    def __post_init__(self) -> None:
        if type(self.expected_version) is not int or not 1 <= self.expected_version <= MAX_VERSION:
            raise InvalidFinancialError("Invalid expected version")
        if not isinstance(self.status, DebtStatus) or not isinstance(
            self.reason_code, BalanceReason
        ):
            raise InvalidFinancialError("Invalid update catalog")
        if (
            not isinstance(self.source, BalanceSource)
            or self.source == BalanceSource.INITIAL_REGISTRATION
        ):
            raise InvalidFinancialError("Invalid update source")
        if self.reason_code not in REASONS[self.status]:
            raise InvalidFinancialError("Incompatible update reason")
        object.__setattr__(
            self, "external_update_reference", technical_reference(self.external_update_reference)
        )
        if self.status == DebtStatus.CANCELLED:
            if self.outstanding_amount is not None:
                raise InvalidFinancialError("Cancellation balance must be omitted")
        else:
            amount = (
                monetary_amount(self.outstanding_amount, positive=self.status == DebtStatus.OPEN)
                if isinstance(self.outstanding_amount, Decimal)
                else None
            )
            if amount is None or (self.status == DebtStatus.SETTLED and amount != 0):
                raise InvalidFinancialError("Invalid update balance")
            object.__setattr__(self, "outstanding_amount", amount)

    def matches(self, snapshot: DebtBalanceVersion) -> bool:
        return (
            self.expected_version == snapshot.version - 1
            and self.status == snapshot.status
            and (
                self.status == DebtStatus.CANCELLED
                or self.outstanding_amount == snapshot.outstanding_amount
            )
            and self.source == snapshot.source
            and self.reason_code == snapshot.reason_code
        )

    def apply(
        self, debt: Debt, actor_id: int, occurred_at: datetime
    ) -> tuple[Debt, DebtBalanceVersion]:
        self.__post_init__()
        if self.expected_version != debt.balance_version:
            raise BalanceConflictError("version_conflict")
        if debt.status != DebtStatus.OPEN:
            raise BalanceConflictError("invalid_transition")
        amount = (
            debt.outstanding_amount
            if self.status == DebtStatus.CANCELLED
            else self.outstanding_amount
        )
        if amount is None:
            raise InvalidFinancialError("Balance required")
        if self.status == DebtStatus.OPEN and amount == debt.outstanding_amount:
            raise BalanceConflictError("no_change")
        if debt.balance_version == MAX_VERSION:
            raise BalanceConflictError("version_conflict")
        occurred_at = max(occurred_at, debt.updated_at)
        updated = replace(
            debt,
            outstanding_amount=amount,
            status=self.status,
            balance_version=debt.balance_version + 1,
            updated_at=occurred_at,
        )
        snapshot = DebtBalanceVersion(
            id=uuid4(),
            tenant_id=debt.tenant_id,
            debt_id=debt.id,
            version=updated.balance_version,
            outstanding_amount=updated.outstanding_amount,
            currency=debt.currency,
            status=self.status,
            occurred_at=occurred_at,
            source=self.source,
            actor_id=actor_id,
            external_update_reference=self.external_update_reference,
            previous_outstanding_amount=debt.outstanding_amount,
            previous_status=debt.status,
            reason_code=self.reason_code,
        )
        return updated, snapshot


@dataclass(frozen=True, slots=True)
class BalanceUpdateResult:
    snapshot: DebtBalanceVersion
    replayed: bool
