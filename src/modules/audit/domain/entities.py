import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from .enums import (
    AuditAction,
    AuditActorKind,
    AuditOutcome,
    AuditReason,
    AuditTargetType,
    valid_result,
)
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

    actor_kind: AuditActorKind | None = None
    consumer_actor_id: UUID | None = None
    consumer_session_id: UUID | None = None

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
        kind = self.actor_kind
        if kind is None:
            kind = (
                AuditActorKind.STAFF
                if self.actor_id is not None
                else AuditActorKind.DECLARED
                if self.actor_ref is not None
                else AuditActorKind.ANONYMOUS
            )
            object.__setattr__(self, "actor_kind", kind)
        if not isinstance(kind, AuditActorKind) or type(self.actor_verified) is not bool:
            raise AuditValidationError("Invalid actor kind")
        if kind == AuditActorKind.CONSUMER:
            if (
                self.actor_id is not None
                or self.actor_ref is not None
                or not self.actor_verified
                or self.tenant_id is None
                or not isinstance(self.consumer_actor_id, UUID)
                or not isinstance(self.consumer_session_id, UUID)
            ):
                raise AuditValidationError("Invalid consumer actor")
        else:
            if self.consumer_actor_id is not None or self.consumer_session_id is not None:
                raise AuditValidationError("Consumer identity requires consumer kind")
            if self.actor_verified != (kind == AuditActorKind.STAFF):
                raise AuditValidationError("Inconsistent actor")
            if kind == AuditActorKind.STAFF:
                if (
                    type(self.actor_id) is not int
                    or self.actor_id <= 0
                    or self.actor_ref is not None
                ):
                    raise AuditValidationError("Invalid authenticated actor")
            elif self.actor_id is not None or (self.actor_ref is not None) != (
                kind == AuditActorKind.DECLARED
            ):
                raise AuditValidationError("Invalid declared actor")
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

        if self.action == AuditAction.POLICY_RESOLVE:
            if self.outcome in (AuditOutcome.SUCCESS, AuditOutcome.DENIED):
                expected = (
                    AuditTargetType.POLICY_VERSION
                    if self.outcome == AuditOutcome.SUCCESS
                    else AuditTargetType.DEBT
                )
                if (
                    self.actor_kind != AuditActorKind.STAFF
                    or self.tenant_id is None
                    or self.target_type != expected
                    or self.target_id is None
                ):
                    raise AuditValidationError("Resolution requires authorized staff and target")
            elif self.target_id is not None:
                raise AuditValidationError("Technical failure cannot claim a selected resource")
