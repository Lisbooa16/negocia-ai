from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.application.sessions import identifiers
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError


@dataclass(frozen=True, slots=True)
class GenerateCounterCommand:
    session_id: UUID
    expected_session_version: int
    expected_offer_revision: UUID
    key: UUID
    budget: CounterBudget
    first_payment_date: date | None = None

    def __post_init__(self) -> None:
        identifiers(self.session_id, self.expected_offer_revision, self.key)
        if (
            type(self.expected_session_version) is not int
            or self.expected_session_version < 1
            or type(self.budget) is not CounterBudget
        ):
            raise NegotiationError("invalid_request", 400)
        self.budget.__post_init__()
        if self.first_payment_date is not None and type(self.first_payment_date) is not date:
            raise NegotiationError("invalid_request", 400)


class CounterRepository(Protocol):
    def counter(
        self, context: ConsumerContext, command: GenerateCounterCommand
    ) -> dict[str, object]: ...

    def handoff(
        self, context: ConsumerContext, session_id: UUID, expected: int, key: UUID
    ) -> dict[str, object]: ...


class GenerateCounterOffer:
    def __init__(self, repository: CounterRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, command: GenerateCounterCommand
    ) -> dict[str, object]:
        require_consumer(context)
        if type(command) is not GenerateCounterCommand:
            raise NegotiationError("invalid_request", 400)
        command.__post_init__()
        return self.repository.counter(context, command)


class RequestHandoff:
    def __init__(self, repository: CounterRepository):
        self.repository = repository

    def execute(
        self, context: ConsumerContext, session_id: UUID, expected: int, key: UUID
    ) -> dict[str, object]:
        require_consumer(context)
        identifiers(session_id, key)
        if type(expected) is not int or expected < 1:
            raise NegotiationError("invalid_request", 400)
        return self.repository.handoff(context, session_id, expected, key)
