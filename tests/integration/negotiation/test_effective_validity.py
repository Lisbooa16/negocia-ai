from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from django.utils import timezone

from modules.negotiation.application.offer_lifecycle import RefreshOfferCommand
from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationSession, OfferRevision
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("change", ["first_due_date", "balance", "debt_due_date", "policy_terms"])
def test_effective_status_is_shared_by_initial_current_refresh_and_check(
    world, monkeypatch, change
):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = DjangoSessionRepository().start(actor, row.id, uuid4()).session
    # Cross a business midnight in two minutes, well inside the offer TTL.
    start = (timezone.now() + timedelta(days=1)).replace(hour=2, minute=59, second=0)
    repo = DjangoOfferRepository(TestAgreementLookup(), lambda: start)
    initial = repo.initial(actor, GenerateInitialCommand(session.id, 1, uuid4()))
    revision_id = UUID(initial["id"])
    version = initial["session_version"]
    if change == "first_due_date":
        repo.clock = lambda: start + timedelta(minutes=2)
    else:
        resolve = repo.resolve

        def changed(*args):
            resolution = resolve(*args)
            if change == "balance":
                return replace(
                    resolution,
                    context=replace(resolution.context, outstanding_amount=Decimal("101")),
                )
            if change == "debt_due_date":
                return replace(
                    resolution,
                    context=replace(
                        resolution.context, due_date=resolution.context.due_date - timedelta(days=1)
                    ),
                )
            selected = resolution.selected
            return replace(
                resolution,
                selected=replace(
                    selected,
                    policy_version=replace(
                        selected.policy_version,
                        terms=replace(
                            selected.policy_version.terms, discount_initial_pct=Decimal("11")
                        ),
                    ),
                ),
            )

        monkeypatch.setattr(repo, "resolve", changed)
    current = repo.current(actor, session.id)
    assert current["status"] == "STALE"
    assert (
        repo.check_option(
            actor, session.id, UUID(initial["options"][0]["id"]), version, revision_id
        )
        == "STALE"
    )
    with repo.authorized(actor, session_id=session.id) as (authenticated, locked_debt):
        aggregate = NegotiationSession.objects.get(id=session.id)
        revision = OfferRevision.objects.get(id=revision_id)
        reason, resolution = repo.check(authenticated, locked_debt, aggregate, repo.clock())
        assert repo.status(aggregate, revision, repo.clock(), reason, resolution) == "STALE"
    with pytest.raises(NegotiationError, match="explicit_refresh_required"):
        repo.initial(actor, GenerateInitialCommand(session.id, version, uuid4()))
    assert OfferRevision.objects.count() == 1
    refreshed = repo.refresh(actor, RefreshOfferCommand(session.id, version, revision_id, uuid4()))
    assert refreshed["status"] == "CURRENT"
    assert refreshed["id"] != initial["id"]
    assert repo.current(actor, session.id)["status"] == "CURRENT"
