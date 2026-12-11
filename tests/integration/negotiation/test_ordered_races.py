from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from django.db import connection, transaction

from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.negotiation.application.counteroffers import (
    GenerateCounterCommand,
    GenerateCounterOffer,
)
from modules.negotiation.application.offers import GenerateInitialCommand, GenerateInitialOffer
from modules.negotiation.application.sessions import CloseNegotiation, StartNegotiation
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import (
    NegotiationEvent,
    NegotiationSession,
    OfferRevision,
)
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from modules.tenancy.infrastructure.django.models import Tenant
from tests.integration.consumer_access.conftest import SyntheticAuthority, debt
from tests.integration.consumer_access.test_concurrency import locked_race
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def setup(world, settings):
    assert connection.vendor == "postgresql"
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-races-idempotency-key-001"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    root, _version = published_policy(row)
    actor = context(tenant, customer)
    sessions = DjangoSessionRepository()
    session = StartNegotiation(sessions).execute(actor, row.id, uuid4()).session
    offers = DjangoOfferRepository(TestAgreementLookup())
    initial = GenerateInitialOffer(offers).execute(
        actor, GenerateInitialCommand(session.id, 1, uuid4())
    )
    command = GenerateCounterCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        uuid4(),
        CounterBudget(Decimal("60"), Decimal("0")),
    )
    return tenant, actor, session, sessions, offers, command, root


def attempt(call):
    try:
        return call()
    except (NegotiationError, ConsumerAccessError) as error:
        return error.code


@pytest.mark.parametrize("winner", ["counter", "close"])
def test_counter_close_both_commit_orders(world, settings, winner):
    tenant, actor, session, sessions, offers, command, _ = setup(world, settings)

    def counter():
        return attempt(lambda: GenerateCounterOffer(offers).execute(actor, command))

    def close():
        return attempt(
            lambda: CloseNegotiation(sessions).execute(
                actor, session.id, command.expected_session_version, uuid4()
            )
        )

    _first, second = locked_race(
        tenant, counter if winner == "counter" else close, close if winner == "counter" else counter
    )
    assert second == "version_conflict"
    assert OfferRevision.objects.count() == (2 if winner == "counter" else 1)
    assert NegotiationSession.objects.get().status == (
        "NEGOTIATING" if winner == "counter" else "CLOSED"
    )
    assert list(NegotiationEvent.objects.order_by("seq").values_list("seq", flat=True)) == list(
        range(1, NegotiationEvent.objects.count() + 1)
    )


@pytest.mark.parametrize("winner", ["counter", "change"])
@pytest.mark.parametrize("change", ["grant", "verification", "tenant", "policy"])
def test_counter_against_revocation_and_policy_both_orders(world, settings, winner, change):
    tenant, actor, _, _, offers, command, root = setup(world, settings)

    def modify():
        if change == "tenant":
            tenant.status = "SUSPENDED"
            tenant.save()
        elif change == "policy":
            with transaction.atomic():
                Tenant.objects.select_for_update().get(id=tenant.id)
                root.enabled = False
                root.save()
        else:
            store = DjangoConsumerAccessStore(SyntheticAuthority())
            resource = (
                actor.principal.grant_id if change == "grant" else actor.principal.verification_id
            )
            store.revoke(tenant.id, resource, change)

    def counter():
        return attempt(lambda: GenerateCounterOffer(offers).execute(actor, command))

    _first, second = locked_race(
        tenant,
        counter if winner == "counter" else modify,
        modify if winner == "counter" else counter,
    )
    assert OfferRevision.objects.count() == (2 if winner == "counter" else 1)
    if winner == "change":
        assert second == ("no_applicable_policy" if change == "policy" else "invalid_credentials")
