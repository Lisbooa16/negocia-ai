from collections.abc import Iterable
from datetime import datetime

from .exceptions import InvalidPolicyError, PolicyStateUnavailableError
from .policy import NegotiationPolicy
from .policy_version import NegotiationPolicyVersion, PolicyAggregate, PolicyVersionStatus
from .validation import utc


def effective_version(
    policy: NegotiationPolicy,
    versions: Iterable[NegotiationPolicyVersion],
    as_of: datetime,
) -> NegotiationPolicyVersion | None:
    """Resolve one validated history without reviving superseded publications."""
    utc(as_of)
    try:
        policy.__post_init__()
        history = sorted(versions, key=lambda version: version.version)
        seen_ids = set()
        seen_numbers = set()
        previous_start = None
        previous_created = policy.created_at
        previous_published = None
        candidate = None
        for version in history:
            PolicyAggregate(policy, version)
            if (
                version.id in seen_ids
                or version.version in seen_numbers
                or version.created_at < previous_created
            ):
                raise InvalidPolicyError("Ambiguous policy history")
            seen_ids.add(version.id)
            seen_numbers.add(version.version)
            previous_created = version.created_at
            if version.status != PolicyVersionStatus.PUBLISHED:
                continue
            start = version.effective_from
            published_at = version.published_at
            if start is None or published_at is None:
                raise InvalidPolicyError("Incomplete publication")
            if (previous_start is not None and start <= previous_start) or (
                previous_published is not None and published_at < previous_published
            ):
                raise InvalidPolicyError("Ambiguous publication order")
            previous_start, previous_published = start, published_at
            if start <= as_of:
                candidate = version
    except InvalidPolicyError:
        raise PolicyStateUnavailableError("Policy history unavailable") from None
    if not policy.enabled or candidate is None:
        return None
    if candidate.effective_until is not None and as_of >= candidate.effective_until:
        return None
    return candidate
