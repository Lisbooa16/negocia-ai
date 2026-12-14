from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction

from modules.negotiation.application.offers import GenerateInitialCommand, GenerateInitialOffer
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import (
    EligibilityDecision,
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

pytestmark = pytest.mark.django_db


def test_all_commercial_history_tables_are_sql_immutable(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    GenerateInitialOffer(DjangoOfferRepository(TestAgreementLookup())).execute(
        actor, GenerateInitialCommand(session.id, 1, uuid4())
    )
    for model, field in [
        (NegotiationEvent, "occurred_at"),
        (NegotiationCommand, "created_at"),
        (EligibilityDecision, "as_of"),
        (OfferRevision, "as_of"),
        (OfferOption, "payable_total"),
    ]:
        original = model.objects.first()
        with pytest.raises(IntegrityError) as error, transaction.atomic():
            model.objects.filter(pk=original.pk).update(**{field: getattr(original, field)})
        assert error.value.__cause__.sqlstate == "23514"
        assert error.value.__cause__.diag.constraint_name == "neg_append_only"
        with pytest.raises(IntegrityError) as error, transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f'DELETE FROM "{model._meta.db_table}" WHERE id=%s', [original.pk])
        assert error.value.__cause__.sqlstate == "23514"


@pytest.mark.parametrize(
    "change,constraint",
    [
        ("customer", "neg_contract_customer_fk"),
        ("tenant", "neg_debt_scope_fk"),
        ("verification", "neg_creator_scope_fk"),
    ],
)
def test_session_composite_scope_rejects_cross_reference(world, change, constraint):
    tenant, other_tenant, customer, other, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
    values = NegotiationSession.objects.values().get()
    values.update(id=uuid4(), status="CLOSED")
    values[
        {"tenant": "tenant_id", "customer": "customer_id", "verification": "actor_verification_id"}[
            change
        ]
    ] = {"tenant": other_tenant.id, "customer": other.id, "verification": uuid4()}[change]
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationSession.objects.create(**values)
    assert error.value.__cause__.sqlstate == "23503"
    assert error.value.__cause__.diag.constraint_name == constraint


@pytest.mark.parametrize("status", ["OFFER_ACCEPTED", "AGREEMENT_CREATED", "COMPLETED"])
def test_reserved_states_cannot_be_inserted_even_through_sql(world, status):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
    values = NegotiationSession.objects.values().get()
    values.update(id=uuid4(), status=status)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationSession.objects.create(**values)
    assert error.value.__cause__.sqlstate == "23514"
    # NEG-7 permits formalization only with a revision and a complete agreement.
    # This incomplete projection is rejected; the runtime catalog remains validated.
    assert error.value.__cause__.diag.constraint_name == "neg_session_offer_projection"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT convalidated FROM pg_constraint WHERE conname='neg_session_runtime_status'"
        )
        assert cursor.fetchone() == (True,)


def test_current_projection_and_session_state_must_agree_in_sql(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationSession.objects.filter(id=session.id).update(current_revision_id=uuid4())
    assert error.value.__cause__.diag.constraint_name == "neg_session_offer_projection"
    NegotiationSession.objects.filter(id=session.id).update(status="ELIGIBILITY_CHECKED", version=2)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationSession.objects.filter(id=session.id).update(status="OFFER_GENERATED", version=3)
    assert error.value.__cause__.diag.constraint_name == "neg_session_offer_projection"
