from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.application.sessions import identifiers
from modules.negotiation.domain.session import NegotiationError


@dataclass(frozen=True, slots=True)
class GenerateInitialCommand:
    session_id: UUID
    expected_session_version: int
    key: UUID
    first_payment_date: date | None = None

    def __post_init__(self) -> None:
        identifiers(self.session_id, self.key)
        if type(self.expected_session_version) is not int or self.expected_session_version < 1:
            raise NegotiationError("invalid_request", 400)
        if self.first_payment_date is not None and type(self.first_payment_date) is not date:
            raise NegotiationError("invalid_request", 400)


class OfferRepository(Protocol):
    def initial(
        self, context: ConsumerContext, command: GenerateInitialCommand
    ) -> dict[str, object]: ...
    def current(self, context: ConsumerContext, session_id: UUID) -> dict[str, object]: ...


class GenerateInitialOffer:
    def __init__(self, repository: OfferRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, command: GenerateInitialCommand
    ) -> dict[str, object]:
        require_consumer(context)
        if type(command) is not GenerateInitialCommand:
            raise NegotiationError("invalid_request", 400)
        command.__post_init__()
        return self.repository.initial(context, command)


class GetCurrentOffer:
    def __init__(self, repository: OfferRepository):
        self.repository = repository

    def execute(self, context: ConsumerContext, session_id: UUID) -> dict[str, object]:
        require_consumer(context)
        identifiers(session_id)
        return self.repository.current(context, session_id)
