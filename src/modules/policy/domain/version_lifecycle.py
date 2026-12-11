from dataclasses import replace
from datetime import datetime

from .exceptions import PolicyStateUnavailableError, PolicyVersionConflictError
from .policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from .validation import MAX_INTEGER, integer, utc


def next_version(latest: int, expected: int) -> int:
    integer(latest, 1, MAX_INTEGER)
    integer(expected, 1, MAX_INTEGER)
    if latest != expected:
        raise PolicyVersionConflictError("version_conflict")
    if latest == MAX_INTEGER:
        raise PolicyVersionConflictError("version_limit_reached")
    return latest + 1


def publish(
    draft: NegotiationPolicyVersion,
    latest: int,
    now: datetime,
    previous_start: datetime | None,
) -> NegotiationPolicyVersion:
    draft.__post_init__()
    utc(now)
    if draft.status == PolicyVersionStatus.PUBLISHED:
        return draft
    if draft.version != latest:
        raise PolicyVersionConflictError("draft_superseded")
    if now < draft.created_at:
        raise PolicyStateUnavailableError("Inconsistent policy clock")
    start = draft.effective_from if draft.effective_from is not None else now
    if start < now:
        raise PolicyVersionConflictError("publication_retroactive")
    if draft.effective_until is not None and draft.effective_until <= start:
        raise PolicyVersionConflictError("invalid_effective_interval")
    if previous_start is not None:
        utc(previous_start)
        if start <= previous_start:
            raise PolicyVersionConflictError("publication_order_conflict")
    return replace(
        draft, status=PolicyVersionStatus.PUBLISHED, published_at=now, effective_from=start
    )
