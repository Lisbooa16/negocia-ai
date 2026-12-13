from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from modules.agreements.domain.consent import AcceptOfferCommand
from modules.agreements.domain.lifecycle import AgreementStatus
from modules.agreements.infrastructure.django.models import (
    Agreement,
    Consent,
    Installment,
    OutboxEvent,
)
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.negotiation.application.counteroffers import GenerateCounterCommand
from modules.negotiation.application.offer_lifecycle import RefreshOfferCommand
from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.agreements.test_agreement_concurrency import attempt
from tests.integration.agreements.test_formalization import setup
from tests.integration.agreements.test_lifecycle import SyntheticPaymentAuthority
from tests.integration.negotiation.test_ordered_races import locked_race

pytestmark = pytest.mark.django_db(transaction=True)


def test_counter_terms_acceptance_receipt_outbox_replay_end_to_end(world, settings):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-e2e-agreement-counter-key-001"
    repo, actor, initial, *_ = setup(world)
    counter = DjangoOfferRepository().counter(
        actor,
        GenerateCounterCommand(
            initial.session_id,
            initial.expected_session_version,
            initial.offer_revision_id,
            uuid4(),
            CounterBudget(Decimal("60"), Decimal("0")),
        ),
    )
    revision, option = UUID(counter["id"]), UUID(counter["options"][0]["id"])
    presented = repo.terms(actor, initial.session_id, revision, option)
    command = AcceptOfferCommand(
        initial.session_id,
        counter["session_version"],
        revision,
        option,
        1,
        presented["terms_hash"],
        True,
        uuid4(),
    )
    accepted = repo.accept(actor, command)
    receipt = repo.get(actor, UUID(accepted["id"]), receipt=True)
    assert receipt["terms"] == presented["terms"]
    assert receipt["terms_hash"] == presented["terms_hash"]
    assert repo.accept(actor, command)["receipt"] == receipt
    assert Agreement.objects.count() == Consent.objects.count() == OutboxEvent.objects.count() == 1
    assert Installment.objects.count() == len(receipt["terms"]["payments"])
    with pytest.raises(NegotiationError):
        repo.accept(actor, replace(command, idempotency_key=uuid4()))


@pytest.mark.parametrize("winner", ["accept", "refresh"])
def test_acceptance_and_refresh_both_lock_orders(world, winner):
    repo, actor, cmd, debt, *_ = setup(world)
    refresh = RefreshOfferCommand(
        cmd.session_id, cmd.expected_session_version, cmd.offer_revision_id, uuid4()
    )

    def accept():
        return attempt(lambda: repo.accept(actor, cmd))

    def refresh_current():
        return attempt(lambda: DjangoOfferRepository().refresh(actor, refresh))

    first, second = locked_race(
        debt.tenant,
        accept if winner == "accept" else refresh_current,
        refresh_current if winner == "accept" else accept,
        first_is_counter=False,
    )
    if winner == "refresh":
        assert first == "refresh_not_required" and isinstance(second, dict)
    else:
        assert isinstance(first, dict) and isinstance(second, str)
    assert Agreement.objects.count() == 1


@pytest.mark.parametrize("winner", ["transition", "negotiate"])
def test_terminal_transition_and_new_negotiation_both_orders(world, winner):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    lifecycle = DjangoAgreementLifecycle(SyntheticPaymentAuthority())

    def transition():
        return lifecycle.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4())

    def negotiate():
        def operation():
            session = DjangoSessionRepository().start(actor, debt.id, uuid4()).session
            return DjangoOfferRepository().initial(
                actor, GenerateInitialCommand(session.id, 1, uuid4())
            )

        return attempt(operation)

    first, second = locked_race(
        debt.tenant,
        transition if winner == "transition" else negotiate,
        negotiate if winner == "transition" else transition,
        first_is_counter=False,
    )
    assert Agreement.objects.get().status == "SETTLED"
    if winner == "transition":
        assert isinstance(second, dict) and second["status"] == "CURRENT"
    else:
        assert first == "active_agreement" and second["status"] == "SETTLED"
