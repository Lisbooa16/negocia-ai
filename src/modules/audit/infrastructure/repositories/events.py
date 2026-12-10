import logging
from datetime import UTC

from django.db import DatabaseError

from modules.audit.application.query import AuditFilters, AuditPage, AuditPagination
from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import (
    AuditAction,
    AuditActorKind,
    AuditOutcome,
    AuditReason,
    AuditTargetType,
)
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.domain.metadata import AuditMetadata
from modules.audit.infrastructure.correlation import correlation_id
from modules.audit.infrastructure.django.models import AuditEvent as Row
from modules.tenancy.application.tenant_context import TenantContext, require_context


def entity(row: Row) -> AuditEvent:
    return AuditEvent(
        id=row.id,
        occurred_at=row.occurred_at.astimezone(UTC),
        action=AuditAction(row.action),
        outcome=AuditOutcome(row.outcome),
        correlation_id=row.correlation_id,
        actor_kind=AuditActorKind(row.actor_kind),
        consumer_actor_id=row.consumer_actor_id,
        consumer_session_id=row.consumer_session_id,
        actor_id=row.actor_id,
        actor_ref=row.actor_ref,
        actor_verified=row.actor_verified,
        tenant_id=row.tenant_id,
        target_type=AuditTargetType(row.target_type) if row.target_type else None,
        target_id=row.target_id,
        reason_code=AuditReason(row.reason_code) if row.reason_code else None,
        metadata=AuditMetadata.sanitize(row.metadata),
    )


class DjangoAuditWriter:
    def append(self, event: AuditEvent) -> None:
        event.__post_init__()
        try:
            Row.objects.create(
                **{
                    name: getattr(event, name)
                    for name in event.__dataclass_fields__
                    if name != "metadata"
                },
                metadata=event.metadata.as_dict(),
            )
        except DatabaseError as exc:
            logging.getLogger("negocia.audit").error(
                "audit_write_unavailable correlation_id=%s", event.correlation_id
            )
            raise AuditUnavailableError("Audit persistence unavailable") from exc


class DjangoAuditReader:
    def list_page(
        self, context: TenantContext, filters: AuditFilters, pagination: AuditPagination
    ) -> AuditPage:
        require_context(context)
        filters.__post_init__()
        pagination.__post_init__()
        rows = Row.objects.filter(tenant_id=context.tenant_id)
        for field, value in (
            ("action", filters.action),
            ("outcome", filters.outcome),
            ("occurred_at__gte", filters.occurred_from),
            ("occurred_at__lte", filters.occurred_to),
        ):
            if value is not None:
                rows = rows.filter(**{field: value})
        try:
            count = rows.count()
            events = tuple(
                entity(row)
                for row in rows.order_by("-occurred_at", "-id")[
                    pagination.offset : pagination.offset + pagination.limit
                ]
            )
        except DatabaseError as exc:
            logging.getLogger("negocia.audit").error(
                "audit_read_unavailable correlation_id=%s", correlation_id()
            )
            raise AuditUnavailableError("Audit query unavailable") from exc
        return AuditPage(events, count, pagination.limit, pagination.offset)
