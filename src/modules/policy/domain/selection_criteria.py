from dataclasses import dataclass
from decimal import Decimal

from .exceptions import InvalidPolicyError
from .policy_terms import amount
from .validation import MAX_INTEGER, integer


@dataclass(frozen=True, slots=True)
class SelectionCriteria:
    min_overdue_days: int | None = None
    max_overdue_days: int | None = None
    min_outstanding_amount: Decimal | None = None
    max_outstanding_amount: Decimal | None = None

    def matches(self, *, overdue_days: int, outstanding_amount: Decimal) -> bool:
        integer(overdue_days, 0, MAX_INTEGER)
        outstanding_amount = amount(outstanding_amount)
        return (
            (self.min_overdue_days is None or overdue_days >= self.min_overdue_days)
            and (self.max_overdue_days is None or overdue_days <= self.max_overdue_days)
            and (
                self.min_outstanding_amount is None
                or outstanding_amount >= self.min_outstanding_amount
            )
            and (
                self.max_outstanding_amount is None
                or outstanding_amount <= self.max_outstanding_amount
            )
        )

    def __post_init__(self) -> None:
        for value in (self.min_overdue_days, self.max_overdue_days):
            if value is not None:
                integer(value, 0, MAX_INTEGER)
        for name in ("min_outstanding_amount", "max_outstanding_amount"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, amount(value))
        if (
            self.min_overdue_days is not None
            and self.max_overdue_days is not None
            and self.min_overdue_days > self.max_overdue_days
        ):
            raise InvalidPolicyError("Invalid overdue range")
        if (
            self.min_outstanding_amount is not None
            and self.max_outstanding_amount is not None
            and self.min_outstanding_amount > self.max_outstanding_amount
        ):
            raise InvalidPolicyError("Invalid outstanding range")
