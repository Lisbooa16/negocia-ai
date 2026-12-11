from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from .exceptions import InvalidPolicyError
from .policy import NegotiationPolicy
from .policy_terms import PolicyTerms
from .selection_criteria import SelectionCriteria
from .validation import MAX_INTEGER, identity, integer, utc


class PolicyVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


@dataclass(frozen=True, slots=True)
class NegotiationPolicyVersion:
    id: UUID
    tenant_id: UUID
    policy_id: UUID
    version: int
    status: PolicyVersionStatus
    terms: PolicyTerms = field(repr=False)
    criteria: SelectionCriteria = field(repr=False)
    priority: int
    effective_from: datetime | None
    effective_until: datetime | None
    created_by: int
    created_at: datetime
    published_at: datetime | None = None

    def __post_init__(self) -> None:
        for value in (self.id, self.tenant_id, self.policy_id):
            identity(value)
        integer(self.version, 1, MAX_INTEGER)
        integer(self.priority, 0, 1000)
        integer(self.created_by, 1, 2**63 - 1)
        utc(self.created_at)
        for timestamp in (self.effective_from, self.effective_until, self.published_at):
            if timestamp is not None:
                utc(timestamp)
        if (
            not isinstance(self.terms, PolicyTerms)
            or not isinstance(self.criteria, SelectionCriteria)
            or not isinstance(self.status, PolicyVersionStatus)
        ):
            raise InvalidPolicyError("Typed version content required")
        self.terms.__post_init__()
        self.criteria.__post_init__()
        if (
            self.effective_from is not None
            and self.effective_until is not None
            and self.effective_until <= self.effective_from
        ):
            raise InvalidPolicyError("Invalid effective interval")
        if self.status == PolicyVersionStatus.DRAFT and self.published_at is not None:
            raise InvalidPolicyError("Draft cannot be published")
        if self.status == PolicyVersionStatus.PUBLISHED and (
            self.published_at is None
            or self.effective_from is None
            or self.published_at < self.created_at
            or self.effective_from < self.published_at
        ):
            raise InvalidPolicyError("Invalid publication timestamps")


@dataclass(frozen=True, slots=True)
class PolicyAggregate:
    policy: NegotiationPolicy
    latest_version: NegotiationPolicyVersion = field(repr=False)

    def __post_init__(self) -> None:
        self.policy.__post_init__()
        self.latest_version.__post_init__()
        if (
            self.latest_version.policy_id != self.policy.id
            or self.latest_version.tenant_id != self.policy.tenant_id
            or self.latest_version.created_at < self.policy.created_at
        ):
            raise InvalidPolicyError("Inconsistent aggregate")
