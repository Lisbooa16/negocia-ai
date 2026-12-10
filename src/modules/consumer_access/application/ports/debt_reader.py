from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext


@dataclass(frozen=True, slots=True)
class ConsumerDebt:
    id: UUID
    creditor_name: str
    outstanding_amount: Decimal
    currency: str
    due_date: date
    balance_version: int


@dataclass(frozen=True, slots=True)
class ConsumerDebtPage:
    results: tuple[ConsumerDebt, ...]
    count: int
    offset: int
    limit: int


class ConsumerDebtReader(Protocol):
    def list_page(self, context: ConsumerContext, offset: int, limit: int) -> ConsumerDebtPage: ...
    def get_by_id(self, context: ConsumerContext, debt_id: UUID) -> ConsumerDebt: ...
