from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from modules.negotiation.application.eligibility import (
    AgreementState,
    EligibilityReason,
    EvaluateEligibility,
)
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import EligibilityDecision, NegotiationSession
from modules.negotiation.infrastructure.eligibility import DjangoEligibilityRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from modules.policy.domain.policy_terms import PolicyTerms
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.shared.domain.currency import Currency
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db


class TestAgreementLookup:
    __test__ = False

    def __init__(self, state=AgreementState.NONE):
        self.state = state

    def lookup(self, tenant_id, debt_id):
        return self.state


def published_policy(row, **changes):
    now = timezone.now() - timedelta(seconds=10)
    actor = get_user_model().objects.create_user(username=uuid4().hex)
    root = NegotiationPolicy.objects.create(
        id=uuid4(),
        tenant_id=row.tenant_id,
        creditor_id=row.creditor_id,
        portfolio_id=None,
        external_reference=uuid4().hex,
        name="Synthetic",
        enabled=True,
        created_at=now,
        updated_at=now,
    )
    terms = asdict(
        PolicyTerms(
            Decimal("0"),
            Decimal("10"),
            Decimal("60"),
            12,
            Decimal("1"),
            Decimal("0"),
            30,
            24,
            Currency.BRL,
        )
    )
    terms.update(changes)
    version = NegotiationPolicyVersion.objects.create(
        id=uuid4(),
        tenant_id=row.tenant_id,
        policy=root,
        version=1,
        status="PUBLISHED",
        **terms,
        priority=100,
        effective_from=now,
        effective_until=None,
        created_by=actor,
        created_at=now,
        published_at=now,
    )
    return root, version


@pytest.mark.parametrize(
    "state,reason",
    [
        (AgreementState.NONE, EligibilityReason.ELIGIBLE),
        (AgreementState.ACTIVE, EligibilityReason.ACTIVE_AGREEMENT),
        (AgreementState.UNAVAILABLE, EligibilityReason.AGREEMENT_CHECK_UNAVAILABLE),
    ],
)
def test_agreement_gate_and_persisted_decision(world, state, reason):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    result = EvaluateEligibility(DjangoEligibilityRepository(TestAgreementLookup(state))).execute(
        actor, session.id, 1
    )
    assert result.reason == reason
    assert EligibilityDecision.objects.get().reason == reason
    assert NegotiationSession.objects.get().status == (
        "ELIGIBILITY_CHECKED" if state == AgreementState.NONE else "OPEN"
    )


def test_production_default_uses_real_agreement_source(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    result = EvaluateEligibility(DjangoEligibilityRepository()).execute(actor, session.id, 1)
    assert result.reason == EligibilityReason.ELIGIBLE
    assert NegotiationSession.objects.get().status == "ELIGIBILITY_CHECKED"


@pytest.mark.parametrize(
    "count,reason",
    [(0, EligibilityReason.NO_APPLICABLE_POLICY), (2, EligibilityReason.POLICY_CONFLICT)],
)
def test_policy_resolution_no_fallback(world, count, reason):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    for _ in range(count):
        published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    result = EvaluateEligibility(DjangoEligibilityRepository(TestAgreementLookup())).execute(
        actor, session.id, 1
    )
    assert result.reason == reason
