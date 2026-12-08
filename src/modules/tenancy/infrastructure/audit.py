import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import UUID

from django.db import transaction

from modules.audit.infrastructure.correlation import correlation_scope
from modules.audit.infrastructure.service import record

logger = logging.getLogger("negocia.tenancy")
_actor_ref: ContextVar[str | None] = ContextVar("tenancy_actor_ref", default=None)


def validate_actor_ref(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}", value):
        raise ValueError("actor_ref must be an operational identifier of 1 to 100 characters")
    return value


@contextmanager
def operational_actor(actor_ref: str | None) -> Iterator[None]:
    """Scope a declared CLI identifier; never establish an authenticated identity."""
    token = _actor_ref.set(validate_actor_ref(actor_ref) if actor_ref is not None else None)
    try:
        with correlation_scope():
            yield
    finally:
        _actor_ref.reset(token)


def event(
    action: str,
    tenant_id: UUID | None,
    resource_id: UUID | None,
    result: str = "success",
    *,
    actor_id: int | None = None,
) -> None:
    record(
        action,
        actor_id=actor_id,
        actor_ref=_actor_ref.get(),
        tenant_id=tenant_id,
        resource_id=resource_id,
        result=result,
    )
    payload = json.dumps(
        {
            "action": action,
            "tenant_id": str(tenant_id) if tenant_id else None,
            "resource_id": str(resource_id) if resource_id else None,
            "actor_ref": _actor_ref.get(),
            "actor_verified": actor_id is not None,
            "actor_id": actor_id,
            "result": result,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )
    if result == "success":
        transaction.on_commit(lambda: logger.info(payload))
    else:
        logger.warning(payload)
