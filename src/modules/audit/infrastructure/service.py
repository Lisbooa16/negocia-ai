import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from django.db import DatabaseError, transaction

from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditOutcome, AuditReason, AuditTargetType
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.domain.metadata import AuditMetadata
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter

logger = logging.getLogger("negocia.audit")


def record(
    action: str,
    *,
    actor_id: int | None = None,
    actor_ref: str | None = None,
    tenant_id: UUID | None = None,
    resource_id: UUID | None = None,
    result: str = "success",
    metadata: AuditMetadata | None = None,
) -> None:
    action = {
        "create_tenant": "tenant.create",
        "create_creditor": "creditor.create",
        "change_tenant_status": "tenant.change_status",
        "change_creditor_status": "creditor.change_status",
    }.get(action, action)
    reasons = {
        "limited": AuditReason.RATE_LIMITED,
        "unavailable": AuditReason.AUTHENTICATION_UNAVAILABLE,
        "membership": AuditReason.MEMBERSHIP_DENIED,
        "role": AuditReason.ROLE_DENIED,
        "scope": AuditReason.RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE,
        "csrf": AuditReason.CSRF_REJECTED,
        "anonymous": AuditReason.NOT_AUTHENTICATED,
        "duplicate": AuditReason.DUPLICATE_RESOURCE,
        "persistence_failure": AuditReason.PERSISTENCE_FAILURE,
    }
    outcome = AuditOutcome.SUCCESS if result == "success" else AuditOutcome.DENIED
    reason = (
        None
        if outcome == AuditOutcome.SUCCESS
        else reasons.get(
            result,
            AuditReason.INVALID_CREDENTIALS
            if action == "auth.login"
            else AuditReason.BUSINESS_RULE_VIOLATION,
        )
    )
    if result in ("unavailable", "persistence_failure"):
        outcome = AuditOutcome.FAILURE
    if outcome != AuditOutcome.SUCCESS:
        resource_id = None
    prefix = action.split(".")[0].upper()
    target = (
        AuditTargetType(prefix) if resource_id and prefix in AuditTargetType.__members__ else None
    )
    event = AuditEvent(
        uuid4(),
        datetime.now(UTC),
        AuditAction(action),
        outcome,
        correlation_id(),
        actor_id=actor_id,
        actor_ref=actor_ref if actor_id is None else None,
        actor_verified=actor_id is not None,
        tenant_id=tenant_id,
        target_type=target,
        target_id=resource_id if target else None,
        reason_code=reason,
        metadata=metadata or AuditMetadata(),
    )
    if outcome == AuditOutcome.SUCCESS and action != "auth.logout":
        DjangoAuditWriter().append(event)
        return
    try:
        with transaction.atomic():
            DjangoAuditWriter().append(event)
    except (AuditUnavailableError, DatabaseError):
        logger.error("audit_write_unavailable correlation_id=%s", event.correlation_id)
