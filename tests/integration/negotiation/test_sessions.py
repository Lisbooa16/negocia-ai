from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.negotiation.application.sessions import (
    CloseNegotiation,
    GetNegotiation,
    StartNegotiation,
)
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import (
    NegotiationCommand,
    NegotiationEvent,
    NegotiationSession,
)
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt, issue, login

pytestmark = pytest.mark.django_db(transaction=True)


def context(tenant, customer):
    _, token = issue(tenant, customer)
    store = DjangoConsumerAccessStore()
    credential, _ = store.exchange(token)
    return store.resolve(credential)


def test_start_resume_new_credential_and_replay(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    principal = context(tenant, customer)
    key = uuid4()
    start = StartNegotiation(DjangoSessionRepository())
    original = start.execute(principal, row.id, key)
    renewed = context(tenant, customer)
    replay = start.execute(renewed, row.id, key)
    resumed = start.execute(renewed, row.id, uuid4())
    assert original.session == replay.session == resumed.session
    assert replay.replayed
    assert NegotiationEvent.objects.count() == 1
    assert NegotiationEvent.objects.get().seq == 1
    DjangoConsumerAccessStore().logout(renewed.credential)
    with pytest.raises(ConsumerAccessError):
        start.execute(renewed, row.id, key)


def test_isolation_and_hidden_debt(world):
    tenant, other_tenant, customer, other, external = world
    row = debt(tenant, customer)
    start = StartNegotiation(DjangoSessionRepository())
    original = start.execute(context(tenant, customer), row.id, uuid4())
    for t, c in [(tenant, other), (other_tenant, external)]:
        actor = context(t, c)
        with pytest.raises(ConsumerAccessError, match="not_found"):
            start.execute(actor, row.id, uuid4())
        with pytest.raises(ConsumerAccessError, match="not_found"):
            GetNegotiation(DjangoSessionRepository()).execute(actor, original.session.id)
    row.creditor.status = "INACTIVE"
    row.creditor.save()
    with pytest.raises(ConsumerAccessError, match="not_found"):
        GetNegotiation(DjangoSessionRepository()).execute(
            context(tenant, customer), original.session.id
        )


def test_expiry_read_does_not_write_and_new_start_terminalizes(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    original = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
    expiry = original.session.expires_at
    repo = DjangoSessionRepository(lambda: expiry)
    assert GetNegotiation(repo).execute(actor, original.session.id).expired
    assert NegotiationSession.objects.get().status == "OPEN"
    assert NegotiationEvent.objects.count() == 1
    new = StartNegotiation(repo).execute(actor, row.id, uuid4())
    assert new.session.id != original.session.id
    assert NegotiationSession.objects.get(id=original.session.id).status == "EXPIRED"
    assert list(
        NegotiationEvent.objects.filter(session_id=original.session.id)
        .order_by("seq")
        .values_list("kind", flat=True)
    ) == ["SESSION_OPENED", "SESSION_EXPIRED"]


def test_close_version_idempotency_and_reopen(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    repo = DjangoSessionRepository()
    original = StartNegotiation(repo).execute(actor, row.id, uuid4())
    key = uuid4()
    close = CloseNegotiation(repo)
    closed = close.execute(actor, original.session.id, 1, key)
    assert closed.session.status == "CLOSED"
    assert close.execute(actor, original.session.id, 1, key).replayed
    with pytest.raises(NegotiationError, match="idempotency_conflict"):
        close.execute(actor, original.session.id, 2, key)
    new = StartNegotiation(repo).execute(actor, row.id, uuid4())
    assert new.session.id != original.session.id


def test_mandatory_audit_failure_rolls_back_all(world, monkeypatch):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)

    def fail(*args, **kwargs):
        raise AuditUnavailableError("unavailable")

    monkeypatch.setattr("modules.negotiation.infrastructure.sessions.consumer_event", fail)
    with pytest.raises(AuditUnavailableError):
        StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
    assert not NegotiationSession.objects.exists()
    assert not NegotiationEvent.objects.exists()
    assert not NegotiationCommand.objects.exists()


def test_concurrent_start_returns_same_session(world):
    assert connection.vendor == "postgresql"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actors = [context(tenant, customer), context(tenant, customer)]
    barrier = Barrier(2)

    def run(actor):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
        finally:
            close_old_connections()

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, actors))
    assert results[0].session == results[1].session
    assert NegotiationSession.objects.count() == NegotiationEvent.objects.count() == 1


def test_sql_constraints_and_immutable_events(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    result = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationSession.objects.filter(id=result.session.id).update(version=0)
    assert error.value.__cause__.diag.constraint_name == "neg_session_lifecycle"
    assert error.value.__cause__.sqlstate == "23514"
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationEvent.objects.update(state_after="CLOSED")
    assert error.value.__cause__.diag.constraint_name == "neg_append_only"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT convalidated, condeferrable, confupdtype, confdeltype FROM pg_constraint WHERE conname='neg_event_session_fk'"
        )
        assert cursor.fetchone() == (True, False, "r", "r")


def test_http_csrf_body_and_reauthentication(world, consumer_client):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    url = f"/api/v1/consumer/debts/{row.id}/negotiations/"
    key = str(uuid4())
    first = consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 200, first.content
    assert first["Cache-Control"].find("no-store") >= 0
    assert (
        consumer_client.post(
            url, {"channel": "VOICE"}, format="json", HTTP_IDEMPOTENCY_KEY=key
        ).status_code
        == 400
    )
    consumer_client.credentials()
    assert consumer_client.post(url, {}, format="json", HTTP_IDEMPOTENCY_KEY=key).status_code == 403


def test_clock_regression(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    with pytest.raises(NegotiationError, match="invalid_clock"):
        StartNegotiation(
            DjangoSessionRepository(lambda: row.updated_at - timedelta(seconds=1))
        ).execute(actor, row.id, uuid4())
    assert timezone.now() > row.updated_at
