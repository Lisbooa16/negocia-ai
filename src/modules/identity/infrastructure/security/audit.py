import json
import logging
from datetime import UTC, datetime
from uuid import UUID

from django.db import transaction

from modules.audit.domain.metadata import AuditMetadata
from modules.audit.infrastructure.service import record

logger = logging.getLogger("negocia.identity")


def security_event(
    action: str,
    *,
    actor_id: int | None = None,
    tenant_id: UUID | None = None,
    resource_id: UUID | None = None,
    result: str = "success",
    metadata: AuditMetadata | None = None,
    actor_ref: str | None = None,
    mandatory: bool = False,
) -> None:
    record(
        action,
        actor_id=actor_id,
        actor_ref=actor_ref,
        tenant_id=tenant_id,
        resource_id=resource_id,
        result=result,
        metadata=metadata,
        mandatory=mandatory,
    )
    payload = json.dumps(
        {
            "action": action,
            "actor_id": actor_id,
            "actor_verified": actor_id is not None,
            "actor_ref": actor_ref,
            "tenant_id": str(tenant_id) if tenant_id else None,
            "resource_id": str(resource_id) if resource_id else None,
            "result": result,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )
    if result == "success":
        transaction.on_commit(lambda: logger.info(payload))
    else:
        logger.warning(payload)
