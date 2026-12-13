from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.negotiation.application.counteroffers import (
    GenerateCounterCommand,
    GenerateCounterOffer,
)
from modules.negotiation.application.offers import GenerateInitialCommand, GenerateInitialOffer
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import (
    NegotiationCommand,
    NegotiationEvent,
    NegotiationSession,
    OfferOption,
    OfferRevision,
)
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def prepare(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    return actor, session, DjangoOfferRepository(TestAgreementLookup())


def test_financial_audit_failure_reverts_revision_projection_events_and_key(world, monkeypatch):
    from modules.negotiation.infrastructure.offers import consumer_event as original

    actor, session, repository = prepare(world)
    command = GenerateInitialCommand(session.id, 1, uuid4())
    with monkeypatch.context() as scoped:

        def fail(action, *args, **kwargs):
            if action == "negotiation.offer.generate":
                raise AuditUnavailableError("unavailable")
            return original(action, *args, **kwargs)

        scoped.setattr("modules.negotiation.infrastructure.offers.consumer_event", fail)
        with pytest.raises(AuditUnavailableError):
            GenerateInitialOffer(repository).execute(actor, command)
    assert OfferRevision.objects.count() == OfferOption.objects.count() == 0
    assert not NegotiationCommand.objects.filter(operation="INITIAL").exists()
    current = NegotiationSession.objects.get(id=session.id)
    assert (
        current.status == "OPEN"
        and current.version == current.event_seq == 1
        and current.current_revision_id is None
    )
    result = GenerateInitialOffer(repository).execute(actor, command)
    assert result["version"] == 1
    assert list(NegotiationEvent.objects.order_by("seq").values_list("seq", flat=True)) == [1, 2, 3]


def test_partial_option_failure_is_atomic(world, monkeypatch):
    from django.db import DatabaseError

    actor, session, repository = prepare(world)
    create = OfferOption.objects.create
    count = 0

    def fail_second(**kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise DatabaseError("synthetic storage failure")
        return create(**kwargs)

    monkeypatch.setattr(OfferOption.objects, "create", fail_second)
    with pytest.raises(DatabaseError):
        GenerateInitialOffer(repository).execute(
            actor, GenerateInitialCommand(session.id, 1, uuid4())
        )
    assert not OfferOption.objects.exists() and not OfferRevision.objects.exists()
    assert NegotiationEvent.objects.count() == 1


def test_counter_no_solution_replay_intent_conflict_and_missing_key(world, settings):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-failure-idempotency-key-0001"
    actor, session, repository = prepare(world)
    initial = GenerateInitialOffer(repository).execute(
        actor, GenerateInitialCommand(session.id, 1, uuid4())
    )
    command = GenerateCounterCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        uuid4(),
        CounterBudget(Decimal("0.01"), Decimal("0")),
    )
    use_case = GenerateCounterOffer(repository)
    assert use_case.execute(actor, command)["reason"] == "NO_FEASIBLE_COUNTEROFFER"
    assert use_case.execute(actor, command)["replayed"]
    assert OfferRevision.objects.count() == 1
    changed = GenerateCounterCommand(
        session.id,
        command.expected_session_version,
        command.expected_offer_revision,
        command.key,
        CounterBudget(Decimal("2"), Decimal("0")),
    )
    with pytest.raises(NegotiationError, match="idempotency_conflict"):
        use_case.execute(actor, changed)
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = ""
    with pytest.raises(NegotiationError, match="idempotency_unavailable"):
        use_case.execute(actor, command)
