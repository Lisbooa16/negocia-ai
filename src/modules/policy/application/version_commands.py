from dataclasses import dataclass, field
from datetime import datetime

from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.domain.validation import MAX_INTEGER, integer, utc


@dataclass(frozen=True, slots=True)
class CreateVersionCommand:
    expected_latest_version: int
    terms: PolicyTerms = field(repr=False)
    criteria: SelectionCriteria = field(repr=False)
    priority: int
    effective_from: datetime | None = None
    effective_until: datetime | None = None

    def __post_init__(self) -> None:
        integer(self.expected_latest_version, 1, MAX_INTEGER)
        integer(self.priority, 0, 1000)
        if not isinstance(self.terms, PolicyTerms) or not isinstance(
            self.criteria, SelectionCriteria
        ):
            raise InvalidPolicyError("Typed snapshot required")
        self.terms.__post_init__()
        self.criteria.__post_init__()
        for value in (self.effective_from, self.effective_until):
            if value is not None:
                utc(value)
        if self.effective_from is not None and self.effective_until is not None:
            if self.effective_until <= self.effective_from:
                raise InvalidPolicyError("Invalid effective interval")


@dataclass(frozen=True, slots=True)
class VersionFilters:
    status: PolicyVersionStatus | None = None

    def __post_init__(self) -> None:
        if self.status is not None and not isinstance(self.status, PolicyVersionStatus):
            raise InvalidPolicyError("Typed status required")


@dataclass(frozen=True, slots=True)
class VersionPage:
    results: tuple[NegotiationPolicyVersion, ...]
    count: int
    offset: int
    limit: int


@dataclass(frozen=True, slots=True)
class PublicationResult:
    replayed: bool
    version: NegotiationPolicyVersion = field(repr=False)
