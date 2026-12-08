from dataclasses import dataclass
from datetime import datetime

from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditOutcome
from modules.audit.domain.exceptions import AuditValidationError


@dataclass(frozen=True, slots=True)
class AuditFilters:
    action: AuditAction | None = None
    outcome: AuditOutcome | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None

    def __post_init__(self) -> None:
        if self.action is not None and not isinstance(self.action, AuditAction):
            raise AuditValidationError("Invalid action filter")
        if self.outcome is not None and not isinstance(self.outcome, AuditOutcome):
            raise AuditValidationError("Invalid outcome filter")
        for value in (self.occurred_from, self.occurred_to):
            if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
                raise AuditValidationError("Aware date required")
        if self.occurred_from and self.occurred_to and self.occurred_from > self.occurred_to:
            raise AuditValidationError("Invalid date interval")


@dataclass(frozen=True, slots=True)
class AuditPagination:
    limit: int = 20
    offset: int = 0

    def __post_init__(self) -> None:
        if (
            type(self.limit) is not int
            or type(self.offset) is not int
            or not 1 <= self.limit <= 100
            or self.offset < 0
        ):
            raise AuditValidationError("Invalid pagination")


@dataclass(frozen=True, slots=True)
class AuditPage:
    results: tuple[AuditEvent, ...]
    count: int
    limit: int
    offset: int
