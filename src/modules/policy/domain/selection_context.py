from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from modules.shared.domain.currency import Currency

from .exceptions import InvalidPolicyError
from .policy_terms import amount
from .validation import identity, integer, utc


def calculate_overdue_days(*, due_date: date, business_date: date) -> int:
    if type(due_date) is not date or type(business_date) is not date:
        raise InvalidPolicyError("Calendar dates required")
    return max(0, (business_date - due_date).days)


@dataclass(frozen=True, slots=True)
class PolicySelectionContext:
    tenant_id: UUID
    debt_id: UUID
    creditor_id: UUID
    portfolio_id: UUID
    outstanding_amount: Decimal = field(repr=False)
    currency: Currency
    balance_version: int
    due_date: date
    business_date: date
    as_of: datetime

    def __post_init__(self) -> None:
        for value in (self.tenant_id, self.debt_id, self.creditor_id, self.portfolio_id):
            identity(value)
        object.__setattr__(self, "outstanding_amount", amount(self.outstanding_amount))
        if not isinstance(self.currency, Currency) or self.currency != Currency.BRL:
            raise InvalidPolicyError("BRL required")
        integer(self.balance_version, 1, 2**63 - 1)
        utc(self.as_of)
        calculate_overdue_days(due_date=self.due_date, business_date=self.business_date)

    @property
    def overdue_days(self) -> int:
        return calculate_overdue_days(due_date=self.due_date, business_date=self.business_date)
