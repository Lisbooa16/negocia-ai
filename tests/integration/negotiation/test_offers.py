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

pytestmark = pytest.mark.django_db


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
