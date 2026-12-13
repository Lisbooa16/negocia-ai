from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from modules.audit.infrastructure.django.models import AuditEvent
from modules.negotiation.application.counteroffers import (
    GenerateCounterCommand,
    GenerateCounterOffer,
    RequestHandoff,
)
from modules.negotiation.application.eligibility import EvaluateEligibility
from modules.negotiation.application.history import GetNegotiationHistory
from modules.negotiation.application.offers import GenerateInitialCommand, GenerateInitialOffer
from modules.negotiation.application.sessions import CloseNegotiation, StartNegotiation
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.infrastructure.django.models import NegotiationEvent
from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository
from modules.negotiation.infrastructure.history import DjangoHistoryRepository
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def test_full_authorized_timeline_across_credentials(world, settings):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-e2e-idempotency-key-0001"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    sessions = DjangoSessionRepository()
    session = StartNegotiation(sessions).execute(actor, row.id, uuid4()).session
    assert StartNegotiation(sessions).execute(actor, row.id, uuid4()).session.id == session.id
    EvaluateEligibility(DjangoEligibilityRepository(TestAgreementLookup())).execute(
        actor, session.id, 1
    )
    offers = DjangoOfferRepository(TestAgreementLookup())
    initial = GenerateInitialOffer(offers).execute(
        actor, GenerateInitialCommand(session.id, 2, uuid4())
    )
    command = GenerateCounterCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        uuid4(),
        CounterBudget(Decimal("60"), Decimal("0")),
    )
    counter = GenerateCounterOffer(offers).execute(actor, command)
    renewed = context(tenant, customer)
    size = NegotiationEvent.objects.filter(session_id=session.id).count()
    assert GenerateCounterOffer(offers).execute(renewed, command)["replayed"]
    assert NegotiationEvent.objects.filter(session_id=session.id).count() == size
    RequestHandoff(offers).execute(renewed, session.id, counter["session_version"], uuid4())
    CloseNegotiation(sessions).execute(renewed, session.id, counter["session_version"], uuid4())
    history = GetNegotiationHistory(DjangoHistoryRepository()).execute(
        renewed, session.id, limit=100
    )["results"]
    assert [event["seq"] for event in history] == list(range(1, len(history) + 1))
    assert [event["kind"] for event in history] == [
        "SESSION_OPENED",
        "ELIGIBILITY_EVALUATED",
        "ELIGIBILITY_EVALUATED",
        "OFFER_GENERATED",
        "OFFER_SUPERSEDED",
        "COUNTER_OFFER_GENERATED",
        "HANDOFF_REQUESTED",
        "SESSION_CLOSED",
    ]
    assert AuditEvent.objects.filter(
        tenant_id=tenant.id, target_id=session.id, action="negotiation.history.read"
    ).exists()
    assert not AuditEvent.objects.filter(tenant_id=tenant.id, action__icontains="accept").exists()
