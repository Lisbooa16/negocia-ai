"""Negotiation lifecycle, independent of credentials, persistence and channels."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID


class NegotiationError(Exception):
    def __init__(self, code: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(code)


class SessionStatus(StrEnum):
    OPEN = "OPEN"
    ELIGIBILITY_CHECKED = "ELIGIBILITY_CHECKED"
    OFFER_GENERATED = "OFFER_GENERATED"
    NEGOTIATING = "NEGOTIATING"
    OFFER_ACCEPTED = "OFFER_ACCEPTED"
    AGREEMENT_CREATED = "AGREEMENT_CREATED"
    COMPLETED = "COMPLETED"
    EXPIRED = "EXPIRED"
    CLOSED = "CLOSED"


OPERATING = tuple(
    SessionStatus(x) for x in ("OPEN", "ELIGIBILITY_CHECKED", "OFFER_GENERATED", "NEGOTIATING")
)

TRANSITIONS = MappingProxyType(
    {
        SessionStatus.OPEN: frozenset({SessionStatus.ELIGIBILITY_CHECKED}),
        SessionStatus.ELIGIBILITY_CHECKED: frozenset({SessionStatus.OFFER_GENERATED}),
        SessionStatus.OFFER_GENERATED: frozenset(
            {SessionStatus.NEGOTIATING, SessionStatus.OFFER_GENERATED, SessionStatus.OFFER_ACCEPTED}
        ),
        SessionStatus.NEGOTIATING: frozenset(
            {SessionStatus.NEGOTIATING, SessionStatus.OFFER_ACCEPTED}
        ),
        SessionStatus.OFFER_ACCEPTED: frozenset({SessionStatus.AGREEMENT_CREATED}),
    }
)


class NegotiationChannel(StrEnum):
    PORTAL = "PORTAL"
    INTERNAL = "INTERNAL"
    WHATSAPP = "WHATSAPP"
    VOICE = "VOICE"


class EventType(StrEnum):
    OFFER_ACCEPTED = "OFFER_ACCEPTED"
    AGREEMENT_CREATED = "AGREEMENT_CREATED"
    SESSION_OPENED = "SESSION_OPENED"
    SESSION_CLOSED = "SESSION_CLOSED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    ELIGIBILITY_EVALUATED = "ELIGIBILITY_EVALUATED"
    OFFER_GENERATED = "OFFER_GENERATED"
    COUNTER_OFFER_GENERATED = "COUNTER_OFFER_GENERATED"
    NO_FEASIBLE_OPTION = "NO_FEASIBLE_OPTION"
    OFFER_SUPERSEDED = "OFFER_SUPERSEDED"
    OFFER_EXPIRED = "OFFER_EXPIRED"
    HANDOFF_REQUESTED = "HANDOFF_REQUESTED"


def utc(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise NegotiationError("invalid_clock", 503)


@dataclass(frozen=True, slots=True)
class NegotiationSession:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    debt_id: UUID
    status: SessionStatus
    version: int
    opened_at: datetime
    updated_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        for value in (self.id, self.tenant_id, self.customer_id, self.debt_id):
            if not isinstance(value, UUID):
                raise NegotiationError("invalid_session", 503)
        for timestamp in (self.opened_at, self.updated_at, self.expires_at):
            utc(timestamp)
        if (
            not isinstance(self.status, SessionStatus)
            or type(self.version) is not int
            or self.version < 1
            or self.updated_at < self.opened_at
            or self.expires_at <= self.opened_at
        ):
            raise NegotiationError("invalid_session", 503)

    def expired(self, now: datetime) -> bool:
        utc(now)
        if now < self.updated_at:
            raise NegotiationError("invalid_clock", 503)
        return now >= self.expires_at

    def transition(
        self, target: SessionStatus, expected: int, now: datetime
    ) -> "NegotiationSession":
        if type(expected) is not int or expected != self.version:
            raise NegotiationError("version_conflict")
        expired = self.expired(now)
        if self.status not in (*OPERATING, SessionStatus.OFFER_ACCEPTED):
            raise NegotiationError("session_terminal")
        if not isinstance(target, SessionStatus):
            raise NegotiationError("invalid_transition")
        if expired:
            if target is not SessionStatus.EXPIRED:
                raise NegotiationError("session_expired")
        elif (target is SessionStatus.CLOSED and self.status not in OPERATING) or (
            target is not SessionStatus.CLOSED and target not in TRANSITIONS[self.status]
        ):
            raise NegotiationError("invalid_transition")
        return replace(self, status=target, version=self.version + 1, updated_at=now)
