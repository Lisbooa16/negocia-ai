from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .cpf import CPF

CSV_HEADER = (
    "cpf",
    "full_name",
    "contract_reference",
    "debt_reference",
    "original_amount",
    "outstanding_amount",
    "due_date",
)


@dataclass(frozen=True, slots=True)
class ImportRow:
    line: int
    cpf: CPF = field(repr=False)
    full_name: str = field(repr=False)
    contract_reference: str = field(repr=False)
    debt_reference: str = field(repr=False)
    original_amount: Decimal = field(repr=False)
    outstanding_amount: Decimal = field(repr=False)
    due_date: date
