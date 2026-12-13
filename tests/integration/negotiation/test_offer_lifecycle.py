from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest

from modules.negotiation.application.offer_lifecycle import (
    CheckOfferUsability,
    RefreshOffer,
    RefreshOfferCommand,
)
from modules.negotiation.application.offers import (
    GenerateInitialCommand,
    GenerateInitialOffer,
    GetCurrentOffer,
)
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import NegotiationEvent, OfferRevision
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db


def test_expiry_boundary_refresh_and_internal_check(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    repo = DjangoOfferRepository(TestAgreementLookup())
    initial = GenerateInitialOffer(repo).execute(
        actor, GenerateInitialCommand(session.id, 1, uuid4())
    )
    revision_id = UUID(initial["id"])
    option_id = UUID(initial["options"][0]["id"])
    expiry = datetime.fromisoformat(initial["expires_at"])
    assert (
        CheckOfferUsability(repo).execute(
            actor, session.id, option_id, initial["session_version"], revision_id
        )
        == "CURRENT"
    )
    for delta in [0, 1]:
        expired = DjangoOfferRepository(
            TestAgreementLookup(), lambda delta=delta: expiry + timedelta(microseconds=delta)
        )
        assert GetCurrentOffer(expired).execute(actor, session.id)["status"] == "EXPIRED"
        assert (
            CheckOfferUsability(expired).execute(
                actor, session.id, option_id, initial["session_version"], revision_id
            )
            == "EXPIRED"
        )
    assert not NegotiationEvent.objects.filter(kind="OFFER_EXPIRED").exists()
    expired = DjangoOfferRepository(TestAgreementLookup(), lambda: expiry)
    command = RefreshOfferCommand(session.id, initial["session_version"], revision_id, uuid4())
    refreshed = RefreshOffer(expired).execute(actor, command)
    assert refreshed["id"] != initial["id"]
    assert refreshed["status"] == "CURRENT"
    assert OfferRevision.objects.get(id=revision_id).expires_at == expiry
    assert (
        NegotiationEvent.objects.filter(kind="OFFER_EXPIRED", revision_id=revision_id).count() == 1
    )
    assert RefreshOffer(expired).execute(actor, command)["replayed"]
    assert (
        CheckOfferUsability(expired).execute(
            actor, session.id, option_id, initial["session_version"], revision_id
        )
        == "SUPERSEDED"
    )
