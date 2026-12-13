from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.domain.entities import ConsumerPrincipal
from modules.negotiation.application.counteroffers import (
    GenerateCounterCommand,
    GenerateCounterOffer,
    RequestHandoff,
)
from modules.negotiation.application.eligibility import EvaluateEligibility
from modules.negotiation.application.history import pagination
from modules.negotiation.application.offer_lifecycle import (
    CheckOfferUsability,
    RefreshOffer,
    RefreshOfferCommand,
)
from modules.negotiation.application.offers import GenerateInitialCommand, GenerateInitialOffer
from modules.negotiation.application.sessions import CloseNegotiation, StartNegotiation
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError


class NoRepositoryCalls:
    def __getattr__(self, name):
        raise AssertionError("Invalid input reached persistence")


@pytest.fixture
def actor():
    return ConsumerContext(
        ConsumerPrincipal(*(uuid4() for _ in range(5))), "synthetic-untrusted-credential"
    )


@pytest.mark.parametrize("version", [True, 0, -1, "1"])
def test_versions_rejected_before_repository(actor, version):
    repository = NoRepositoryCalls()
    for use_case in [CloseNegotiation(repository), RequestHandoff(repository)]:
        with pytest.raises(NegotiationError, match="invalid_request"):
            use_case.execute(actor, uuid4(), version, uuid4())
    with pytest.raises(NegotiationError, match="invalid_request"):
        EvaluateEligibility(repository).execute(actor, uuid4(), version)
    with pytest.raises(NegotiationError, match="invalid_request"):
        CheckOfferUsability(repository).execute(actor, uuid4(), uuid4(), version, uuid4())
    with pytest.raises(NegotiationError, match="invalid_request"):
        GenerateInitialCommand(uuid4(), version, uuid4())
    with pytest.raises(NegotiationError, match="invalid_request"):
        RefreshOfferCommand(uuid4(), version, uuid4(), uuid4())
    with pytest.raises(NegotiationError, match="invalid_request"):
        GenerateCounterCommand(
            uuid4(), version, uuid4(), uuid4(), CounterBudget(Decimal("1"), Decimal("0"))
        )


@pytest.mark.parametrize("use_case", [GenerateInitialOffer, GenerateCounterOffer, RefreshOffer])
def test_untyped_commands_rejected(actor, use_case):
    with pytest.raises(NegotiationError, match="invalid_request"):
        use_case(NoRepositoryCalls()).execute(actor, {})


def test_external_dates_are_calendar_dates_only():
    timestamp = datetime(2026, 12, 11, tzinfo=UTC)
    with pytest.raises(NegotiationError, match="invalid_request"):
        GenerateInitialCommand(uuid4(), 1, uuid4(), timestamp)
    with pytest.raises(NegotiationError, match="invalid_request"):
        RefreshOfferCommand(uuid4(), 1, uuid4(), uuid4(), timestamp)
    with pytest.raises(NegotiationError, match="invalid_request"):
        GenerateCounterCommand(
            uuid4(), 1, uuid4(), uuid4(), CounterBudget(Decimal("1"), Decimal("0")), timestamp
        )
    with pytest.raises(NegotiationError, match="invalid_request"):
        GenerateCounterCommand(uuid4(), 1, uuid4(), uuid4(), None)


@pytest.mark.parametrize(
    "after,limit", [(-1, 20), (True, 20), (0, 0), (0, 101), (0, True), (2147483648, 20)]
)
def test_cursor_is_bounded_strict_integer(after, limit):
    with pytest.raises(NegotiationError, match="invalid_pagination"):
        pagination(after, limit)


def test_uuid_is_technical_identifier_not_arbitrary_string(actor):
    with pytest.raises(NegotiationError, match="invalid_request"):
        StartNegotiation(NoRepositoryCalls()).execute(actor, "untrusted", uuid4())
