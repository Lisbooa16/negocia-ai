from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID

from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.negotiation.application.sessions import identifiers
from modules.negotiation.domain.session import NegotiationError


@dataclass(frozen=True, slots=True)
class RefreshOfferCommand:
    session_id: UUID
    expected_session_version: int
    expected_offer_revision: UUID
    key: UUID
    first_payment_date: date | None = None

    def __post_init__(self) -> None:
        identifiers(self.session_id, self.expected_offer_revision, self.key)
        if type(self.expected_session_version) is not int or self.expected_session_version < 1:
            raise NegotiationError("invalid_request", 400)
        if self.first_payment_date is not None and type(self.first_payment_date) is not date:
            raise NegotiationError("invalid_request", 400)


class LifecycleRepository(Protocol):
    def refresh(
        self, context: ConsumerContext, command: RefreshOfferCommand
    ) -> dict[str, object]: ...
    def check_option(
        self,
        context: ConsumerContext,
        session_id: UUID,
        option_id: UUID,
        expected: int,
        revision_id: UUID,
    ) -> str: ...


class RefreshOffer:
    def __init__(self, repository: LifecycleRepository):
        self.repository = repository

    def execute(self, context: ConsumerContext, command: RefreshOfferCommand) -> dict[str, object]:
        require_consumer(context)
        if type(command) is not RefreshOfferCommand:
            raise NegotiationError("invalid_request", 400)
        command.__post_init__()
        return self.repository.refresh(context, command)


class CheckOfferUsability:
    """Internal precondition only. Does not accept, reserve or record consent."""

    def __init__(self, repository: LifecycleRepository):
        self.repository = repository

    def execute(
        self,
        context: ConsumerContext,
        session_id: UUID,
        option_id: UUID,
        expected: int,
        revision_id: UUID,
    ) -> str:
        require_consumer(context)
        identifiers(session_id, option_id, revision_id)
        if type(expected) is not int or expected < 1:
            raise NegotiationError("invalid_request", 400)
        return self.repository.check_option(context, session_id, option_id, expected, revision_id)
