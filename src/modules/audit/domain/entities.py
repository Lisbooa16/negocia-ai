import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from .enums import AuditAction, AuditOutcome, AuditReason, AuditTargetType, valid_result
from .exceptions import AuditValidationError
from .metadata import AuditMetadata


@dataclass(frozen=True, slots=True)
class AuditEvent:
    id: UUID
    occurred_at: datetime
    action: AuditAction
    outcome: AuditOutcome
    correlation_id: UUID
    actor_id: int | None = None
    actor_ref: str | None = None
    actor_verified: bool = False
    tenant_id: UUID | None = None
    target_type: AuditTargetType | None = None
    target_id: UUID | None = None
    reason_code: AuditReason | None = None
    metadata: AuditMetadata = field(default_factory=AuditMetadata)

    def __post_init__(self) -> None:
        for value in (self.id, self.correlation_id):
            if not isinstance(value, UUID):
                raise AuditValidationError("UUID required")
        for optional_id in (self.tenant_id, self.target_id):
            if optional_id is not None and not isinstance(optional_id, UUID):
                raise AuditValidationError("Invalid optional UUID")
        if not isinstance(self.occurred_at, datetime) or self.occurred_at.utcoffset() != timedelta(
            0
        ):
            raise AuditValidationError("UTC aware timestamp required")
        for catalog_value, enum in (
            (self.action, AuditAction),
            (self.outcome, AuditOutcome),
            (self.reason_code, AuditReason),
            (self.target_type, AuditTargetType),
        ):
            if catalog_value is None and enum in (AuditReason, AuditTargetType):
                continue
            if not isinstance(catalog_value, enum):
                raise AuditValidationError("Invalid catalog value")
        if type(self.actor_verified) is not bool or self.actor_verified != (
            self.actor_id is not None
        ):
            raise AuditValidationError("Inconsistent actor")
        if self.actor_id is not None and (
            type(self.actor_id) is not int or self.actor_id <= 0 or self.actor_ref is not None
        ):
            raise AuditValidationError("Invalid authenticated actor")
        if self.actor_ref is not None and (
            not isinstance(self.actor_ref, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}", self.actor_ref)
        ):
            raise AuditValidationError("Invalid declared actor")
        if not isinstance(self.metadata, AuditMetadata):
            raise AuditValidationError("Typed immutable metadata required")
        self.metadata.__post_init__()
        if (self.target_id is None) != (self.target_type is None):
            raise AuditValidationError("Target requires type and identifier")
        if self.action in (AuditAction.LOGIN, AuditAction.LOGOUT) and (
            self.tenant_id is not None or self.target_id is not None
        ):
            raise AuditValidationError("Authentication events are global")
        if not valid_result(self.action, self.outcome, self.reason_code):
            raise AuditValidationError("Invalid result combination")
