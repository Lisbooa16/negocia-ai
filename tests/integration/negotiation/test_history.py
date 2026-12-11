from time import perf_counter
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.identity.infrastructure.django.models import Membership
from modules.negotiation.application.history import (
    GetNegotiationHistory,
    GetStaffNegotiationHistory,
)
from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import NegotiationEvent, NegotiationSession
from modules.negotiation.infrastructure.history import DjangoHistoryRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from modules.tenancy.application.tenant_context import TenantContext
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("size", [1, 100, 1000])
def test_history_sql_cursor_query_count(world, size):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    NegotiationEvent.objects.bulk_create(
        [
            NegotiationEvent(
                tenant_id=tenant.id,
                customer_id=customer.id,
                debt_id=row.id,
                session_id=session.id,
                seq=seq,
                occurred_at=session.opened_at,
                kind="HANDOFF_REQUESTED",
                actor_verification_id=actor.principal.verification_id,
                correlation_id=uuid4(),
                state_before="OPEN",
                state_after="OPEN",
            )
            for seq in range(2, size + 1)
        ]
    )
    NegotiationSession.objects.filter(id=session.id).update(event_seq=size)
    started = perf_counter()
    with CaptureQueriesContext(connection) as queries:
        page = GetNegotiationHistory(DjangoHistoryRepository()).execute(actor, session.id, limit=20)
    elapsed = perf_counter() - started
    assert len(page["results"]) == min(size, 20)
    assert len(queries) <= 25
    assert all("actor_verification_id" not in result for result in page["results"])
    print(f"history {size}: queries={len(queries)} seconds={elapsed:.6f}")
    if size > 20:
        next_page = GetNegotiationHistory(DjangoHistoryRepository()).execute(
            actor, session.id, after=page["next_after"], limit=20
        )
        assert next_page["results"][0]["seq"] == 21


@pytest.mark.parametrize("role", ["MANAGER", "OPERATOR"])
def test_staff_history_requires_current_membership(world, role):
    from modules.identity.domain.exceptions import AccessDeniedError

    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    user = get_user_model().objects.create_user(username=uuid4().hex)
    membership = Membership.objects.create(tenant=tenant, user=user, role=role)
    use_case = GetStaffNegotiationHistory(DjangoHistoryRepository())
    staff = TenantContext(tenant.id, user.pk)
    assert use_case.execute(staff, session.id)["results"][0]["kind"] == "SESSION_OPENED"
    membership.status = "INACTIVE"
    membership.save()
    with pytest.raises(AccessDeniedError):
        use_case.execute(staff, session.id)


def test_history_credential_revocation(world):
    from modules.consumer_access.domain.entities import ConsumerAccessError

    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    DjangoConsumerAccessStore().logout(actor.credential)
    with pytest.raises(ConsumerAccessError):
        GetNegotiationHistory(DjangoHistoryRepository()).execute(actor, session.id)
