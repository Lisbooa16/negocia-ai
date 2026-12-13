from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.domain.session import NegotiationError, NegotiationSession


@dataclass(frozen=True, slots=True)
class SessionResult:
    session: NegotiationSession
    expired: bool
    replayed: bool = False


class SessionRepository(Protocol):
    def start(self, context: ConsumerContext, debt_id: UUID, key: UUID) -> SessionResult: ...
    def get(self, context: ConsumerContext, session_id: UUID) -> SessionResult: ...
    def close(
        self, context: ConsumerContext, session_id: UUID, expected: int, key: UUID
    ) -> SessionResult: ...


def identifiers(*values: UUID) -> None:
    if any(not isinstance(value, UUID) for value in values):
        raise NegotiationError("invalid_request", 400)


class StartNegotiation:
    def __init__(self, repository: SessionRepository):
        self.repository = repository

    def execute(self, context: ConsumerContext, debt_id: UUID, key: UUID) -> SessionResult:
        require_consumer(context)
        identifiers(debt_id, key)
        return self.repository.start(context, debt_id, key)


class GetNegotiation:
    def __init__(self, repository: SessionRepository):
        self.repository = repository

    def execute(self, context: ConsumerContext, session_id: UUID) -> SessionResult:
        require_consumer(context)
        identifiers(session_id)
        return self.repository.get(context, session_id)


class ResumeNegotiation(GetNegotiation):
    """Resume is an authenticated read, without TTL extension or new commercial event."""


class CloseNegotiation:
    def __init__(self, repository: SessionRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, session_id: UUID, expected: int, key: UUID
    ) -> SessionResult:
        require_consumer(context)
        identifiers(session_id, key)
        if type(expected) is not int or expected < 1:
            raise NegotiationError("invalid_request", 400)
        return self.repository.close(context, session_id, expected, key)
