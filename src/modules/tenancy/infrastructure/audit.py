import json
import logging
from datetime import UTC, datetime
from uuid import UUID

from django.db import transaction

logger = logging.getLogger("negocia.tenancy")


def event(
    action: str, tenant_id: UUID | None, resource_id: UUID | None, result: str = "success"
) -> None:
    payload = json.dumps(
        {
            "action": action,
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
