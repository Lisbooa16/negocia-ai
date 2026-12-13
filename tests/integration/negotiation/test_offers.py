from uuid import uuid4

import pytest

from modules.negotiation.application.offers import (
    GenerateInitialCommand,
    GenerateInitialOffer,
    GetCurrentOffer,
)
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import OfferOption, OfferRevision
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def test_initial_persists_and_replay_new_credential(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    repo = DjangoOfferRepository(TestAgreementLookup())
    command = GenerateInitialCommand(session.id, 1, uuid4())
    result = GenerateInitialOffer(repo).execute(actor, command)
    assert result["status"] == "CURRENT"
    assert result["options"][0]["mode"] == "CASH"
    assert result["options"][1]["mode"] == "INSTALLMENTS"
    assert OfferRevision.objects.count() == 1
    assert OfferOption.objects.count() == 2
    renewed = context(tenant, customer)
    replay = GenerateInitialOffer(repo).execute(renewed, command)
    assert replay["replayed"] is True
    assert replay["id"] == result["id"]
    assert GetCurrentOffer(repo).execute(renewed, session.id)["options"] == result["options"]


def test_counter_supersedes_without_mutating_original(world, settings):
    from decimal import Decimal
    from uuid import UUID

    from modules.negotiation.application.counteroffers import (
        GenerateCounterCommand,
        GenerateCounterOffer,
    )
    from modules.negotiation.domain.counteroffers import CounterBudget

    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-idempotency-key-000001"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    repo = DjangoOfferRepository(TestAgreementLookup())
    initial_command = GenerateInitialCommand(session.id, 1, uuid4())
    initial = GenerateInitialOffer(repo).execute(actor, initial_command)
    original = list(OfferOption.objects.values())
    command = GenerateCounterCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        uuid4(),
        CounterBudget(Decimal("60"), Decimal("0")),
    )
    counter = GenerateCounterOffer(repo).execute(actor, command)
    assert counter["source"] == "COUNTER"
    assert counter["session_version"] == initial["session_version"] + 1
    assert len(counter["options"][0]["payments"]) == 2
    assert list(OfferOption.objects.filter(revision_id=initial["id"]).values()) == original
    assert GenerateInitialOffer(repo).execute(actor, initial_command)["status"] == "SUPERSEDED"
    assert GenerateCounterOffer(repo).execute(actor, command)["replayed"]
    assert repo.handoff(actor, session.id, counter["session_version"], uuid4())["requested"]


def test_default_gate_blocks_initial_without_financial_records(world):
    from modules.negotiation.domain.session import NegotiationError

    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    with pytest.raises(NegotiationError, match="agreement_check_unavailable"):
        GenerateInitialOffer(DjangoOfferRepository()).execute(
            actor, GenerateInitialCommand(session.id, 1, uuid4())
        )
    assert not OfferRevision.objects.exists()


def test_no_feasible_initial_replay_audited_without_new_events(world):
    from decimal import Decimal

    from modules.audit.infrastructure.django.models import AuditEvent
    from modules.negotiation.infrastructure.django.models import NegotiationEvent

    tenant, _, customer, *_ = world
    row = debt(tenant, customer, outstanding_amount=Decimal("0.01"))
    published_policy(row, discount_initial_pct=Decimal("99.99"), discount_max_pct=Decimal("99.99"))
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    use_case = GenerateInitialOffer(DjangoOfferRepository(TestAgreementLookup()))
    command = GenerateInitialCommand(session.id, 1, uuid4())
    assert use_case.execute(actor, command)["reason"] == "NO_FEASIBLE_OFFER"
    count = NegotiationEvent.objects.count()
    assert use_case.execute(actor, command)["replayed"]
    assert NegotiationEvent.objects.count() == count
    assert (
        AuditEvent.objects.filter(action="negotiation.offer.generate", target_id=session.id).count()
        == 2
    )
    assert not OfferRevision.objects.exists()
