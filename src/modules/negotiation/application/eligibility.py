from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.application.sessions import identifiers
from modules.policy.domain.policy_resolution import PolicyResolution


class AgreementState(StrEnum):
    NONE = "NONE"
    ACTIVE = "ACTIVE"
    UNAVAILABLE = "UNAVAILABLE"


class ActiveAgreementLookup(Protocol):
    """Local transactional lookup; implementations must not do network I/O under locks."""

    def lookup(self, tenant_id: UUID, debt_id: UUID) -> AgreementState: ...


class EligibilityReason(StrEnum):
    FINANCIAL_SETTLEMENT_PENDING = "FINANCIAL_SETTLEMENT_PENDING"
    ELIGIBLE = "ELIGIBLE"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    SESSION_TERMINAL = "SESSION_TERMINAL"
    DEBT_NOT_OPEN = "DEBT_NOT_OPEN"
    NON_POSITIVE_BALANCE = "NON_POSITIVE_BALANCE"
    UNSUPPORTED_CURRENCY = "UNSUPPORTED_CURRENCY"
    INACTIVE_CHAIN = "INACTIVE_CHAIN"
    ACTIVE_AGREEMENT = "ACTIVE_AGREEMENT"
    NO_APPLICABLE_POLICY = "NO_APPLICABLE_POLICY"
    POLICY_CONFLICT = "POLICY_CONFLICT"
    AGREEMENT_CHECK_UNAVAILABLE = "AGREEMENT_CHECK_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class EligibilityResult:
    id: UUID
    session_id: UUID
    reason: EligibilityReason
    as_of: datetime
    business_date: date
    resolution: PolicyResolution | None


class EligibilityRepository(Protocol):
    def evaluate(
        self, context: ConsumerContext, session_id: UUID, expected: int
    ) -> EligibilityResult: ...


class EvaluateEligibility:
    def __init__(self, repository: EligibilityRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, session_id: UUID, expected: int
    ) -> EligibilityResult:
        require_consumer(context)
        identifiers(session_id)
        from modules.negotiation.domain.session import NegotiationError

        if type(expected) is not int or expected < 1:
            raise NegotiationError("invalid_request", 400)
        return self.repository.evaluate(context, session_id, expected)
