"""Evidence is obtained from a trusted port, never from an HTTP status payload."""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID

from modules.negotiation.domain.session import NegotiationError, utc


class AgreementStatus(StrEnum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    ACTIVE = "ACTIVE"
    OVERDUE = "OVERDUE"
    BREACHED = "BREACHED"
    SETTLED = "SETTLED"
    CANCELLED = "CANCELLED"


BLOCKING = (AgreementStatus.PENDING_PAYMENT, AgreementStatus.ACTIVE, AgreementStatus.OVERDUE)
TRANSITIONS = MappingProxyType(
    {
        AgreementStatus.PENDING_PAYMENT: frozenset(
            {
                AgreementStatus.ACTIVE,
                AgreementStatus.OVERDUE,
                AgreementStatus.SETTLED,
                AgreementStatus.CANCELLED,
            }
        ),
        AgreementStatus.ACTIVE: frozenset(
            {AgreementStatus.OVERDUE, AgreementStatus.SETTLED, AgreementStatus.CANCELLED}
        ),
        AgreementStatus.OVERDUE: frozenset(
            {
                AgreementStatus.ACTIVE,
                AgreementStatus.BREACHED,
                AgreementStatus.SETTLED,
                AgreementStatus.CANCELLED,
            }
        ),
        AgreementStatus.BREACHED: frozenset(),
        AgreementStatus.SETTLED: frozenset(),
        AgreementStatus.CANCELLED: frozenset(),
    }
)


class TransitionReason(StrEnum):
    PAYMENT_CONFIRMED = "PAYMENT_CONFIRMED"
    OBLIGATION_OVERDUE = "OBLIGATION_OVERDUE"
    REGULARIZATION_CONFIRMED = "REGULARIZATION_CONFIRMED"
    FULL_SETTLEMENT_CONFIRMED = "FULL_SETTLEMENT_CONFIRMED"
    BREACH_APPROVED = "BREACH_APPROVED"
    CANCELLATION_APPROVED = "CANCELLATION_APPROVED"


@dataclass(frozen=True, slots=True)
class TransitionEvidence:
    tenant_id: UUID
    agreement_id: UUID
    agreement_version: int
    target: AgreementStatus
    reason: TransitionReason
    reference: UUID
    observed_at: datetime
    # Trusted authority must establish the applicable facts and rule approval.
    facts_confirmed: bool
    rule_version: UUID | None = None


@dataclass(frozen=True, slots=True)
class Agreement:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    debt_id: UUID
    status: AgreementStatus
    version: int
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if any(
            type(v) is not UUID for v in (self.id, self.tenant_id, self.customer_id, self.debt_id)
        ):
            raise NegotiationError("invalid_agreement", 503)
        utc(self.created_at)
        utc(self.updated_at)
        if (
            type(self.version) is not int
            or self.version < 1
            or not isinstance(self.status, AgreementStatus)
            or self.updated_at < self.created_at
        ):
            raise NegotiationError("invalid_agreement", 503)

    def transition(
        self, target: AgreementStatus, expected: int, now: datetime, evidence: TransitionEvidence
    ) -> "Agreement":
        self.__post_init__()
        utc(now)
        if type(expected) is not int or expected != self.version:
            raise NegotiationError("version_conflict")
        if not isinstance(target, AgreementStatus) or target not in TRANSITIONS[self.status]:
            raise NegotiationError("invalid_transition")
        if now < self.updated_at:
            raise NegotiationError("invalid_clock", 503)
        if type(evidence) is not TransitionEvidence:
            raise NegotiationError("evidence_unavailable", 503)
        utc(evidence.observed_at)
        required = {
            AgreementStatus.ACTIVE: TransitionReason.REGULARIZATION_CONFIRMED
            if self.status is AgreementStatus.OVERDUE
            else TransitionReason.PAYMENT_CONFIRMED,
            AgreementStatus.OVERDUE: TransitionReason.OBLIGATION_OVERDUE,
            AgreementStatus.SETTLED: TransitionReason.FULL_SETTLEMENT_CONFIRMED,
            AgreementStatus.BREACHED: TransitionReason.BREACH_APPROVED,
            AgreementStatus.CANCELLED: TransitionReason.CANCELLATION_APPROVED,
        }[target]
        if (
            evidence.tenant_id != self.tenant_id
            or evidence.agreement_id != self.id
            or type(evidence.agreement_version) is not int
            or evidence.agreement_version != expected
            or evidence.target is not target
            or evidence.reason is not required
            or type(evidence.reference) is not UUID
            or evidence.facts_confirmed is not True
            or not self.updated_at <= evidence.observed_at <= now
            or (evidence.rule_version is not None and type(evidence.rule_version) is not UUID)
            or (
                target in {AgreementStatus.BREACHED, AgreementStatus.CANCELLED}
                and evidence.rule_version is None
            )
        ):
            raise NegotiationError("invalid_evidence")
        return replace(self, status=target, version=self.version + 1, updated_at=now)
