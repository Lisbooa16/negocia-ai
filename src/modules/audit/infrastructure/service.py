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
    mandatory: bool = False,
) -> None:
    action = {
        "create_tenant": "tenant.create",
        "create_creditor": "creditor.create",
        "change_tenant_status": "tenant.change_status",
        "change_creditor_status": "creditor.change_status",
    }.get(action, action)
    reasons = {
        "invalid_context": AuditReason.INVALID_CONTEXT,
        "limited": AuditReason.RATE_LIMITED,
        "unavailable": AuditReason.AUTHENTICATION_UNAVAILABLE,
        "membership": AuditReason.MEMBERSHIP_DENIED,
        "role": AuditReason.ROLE_DENIED,
        "scope": AuditReason.RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE,
        "csrf": AuditReason.CSRF_REJECTED,
        "anonymous": AuditReason.NOT_AUTHENTICATED,
        "duplicate": AuditReason.DUPLICATE_RESOURCE,
        "persistence_failure": AuditReason.PERSISTENCE_FAILURE,
        "delivery_unavailable": AuditReason.DELIVERY_UNAVAILABLE,
        "rate_limiter_unavailable": AuditReason.RATE_LIMITER_UNAVAILABLE,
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
    if result in (
        "unavailable",
        "persistence_failure",
        "delivery_unavailable",
        "rate_limiter_unavailable",
    ):
        outcome = AuditOutcome.FAILURE
    if outcome != AuditOutcome.SUCCESS and not mandatory:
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
    # Mandatory business events must propagate failure to the owning transaction,
    # regardless of their outcome. Denials outside it remain best effort.
    if mandatory or (outcome == AuditOutcome.SUCCESS and action != "auth.logout"):
        DjangoAuditWriter().append(event)
        return
    try:
        with transaction.atomic():
            DjangoAuditWriter().append(event)
    except (AuditUnavailableError, DatabaseError):
        logger.error("audit_write_unavailable correlation_id=%s", event.correlation_id)
