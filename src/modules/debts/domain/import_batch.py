import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from .contract import technical_reference, validate_identity, validate_timestamp
from .exceptions import InvalidFinancialError


class ImportStatus(StrEnum):
    COMPLETED = "COMPLETED"


@dataclass(frozen=True, slots=True)
class ImportBatch:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    portfolio_id: UUID
    idempotency_key: str = field(repr=False)
    content_fingerprint: str = field(repr=False)
    fingerprint_key_version: str = field(repr=False)
    schema_version: str
    status: ImportStatus
    total_rows: int
    customers_created: int
    customers_reused: int
    contracts_created: int
    contracts_reused: int
    debts_created: int
    debts_skipped: int
    actor_id: int
    created_at: datetime
    completed_at: datetime

    def __post_init__(self) -> None:
        validate_identity(self.id, self.tenant_id, self.creditor_id, self.portfolio_id)
        validate_timestamp(self.created_at)
        validate_timestamp(self.completed_at)
        object.__setattr__(self, "idempotency_key", technical_reference(self.idempotency_key))
        counts = (
            self.total_rows,
            self.customers_created,
            self.customers_reused,
            self.contracts_created,
            self.contracts_reused,
            self.debts_created,
            self.debts_skipped,
        )
        if (
            any(type(v) is not int or v < 0 for v in counts)
            or self.total_rows < 1
            or self.debts_created + self.debts_skipped != self.total_rows
            or not 1 <= self.customers_created + self.customers_reused <= self.total_rows
            or not 1 <= self.contracts_created + self.contracts_reused <= self.total_rows
            or type(self.actor_id) is not int
            or self.actor_id < 1
            or self.completed_at < self.created_at
            or self.schema_version != "v1"
            or not isinstance(self.status, ImportStatus)
            or not re.fullmatch(r"[0-9a-f]{64}", self.content_fingerprint)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", self.fingerprint_key_version)
        ):
            raise InvalidFinancialError("Invalid import batch")


@dataclass(frozen=True, slots=True)
class ImportResult:
    batch: ImportBatch
    replayed: bool
