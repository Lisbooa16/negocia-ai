from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import connection, connections, transaction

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
from tests.integration.consumer_access.test_concurrency import wait_for_lock
from tests.integration.negotiation.test_eligibility import TestAgreementLookup, published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def locked_race(tenant, first, second, *, first_is_counter=True):
    """Observe contention at the actual persistence commit, without wrapping CPU work."""
    ready, pids = Event(), []
    db = connections["default"]
    original_commit = db.commit
    commits = 0
    future = None

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            return second()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(1) as pool:

        def commit():
            nonlocal commits, future
            commits += 1
            if commits == (2 if first_is_counter else 1):
                future = pool.submit(worker)
                assert ready.wait(10)
                wait_for_lock(pids[0])
            original_commit()

        with patch.object(db, "commit", commit):
            if first_is_counter:
                result = first()
            else:
                with transaction.atomic():
                    Tenant.objects.select_for_update().get(id=tenant.id)
                    result = first()
        assert future is not None
        return result, future.result(20)


def setup(world, settings, **terms):
    assert connection.vendor == "postgresql"
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = "synthetic-neg6-races-idempotency-key-001"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    root, _version = published_policy(row, **terms)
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
        tenant,
        counter if winner == "counter" else close,
        close if winner == "counter" else counter,
        first_is_counter=winner == "counter",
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
        first_is_counter=winner == "counter",
    )
    assert OfferRevision.objects.count() == (2 if winner == "counter" else 1)
    if winner == "change":
        assert second == ("no_applicable_policy" if change == "policy" else "invalid_credentials")


@pytest.mark.parametrize("winner", ["counter", "change"])
@pytest.mark.parametrize("change", ["balance", "publication"])
def test_counter_against_real_financial_writers(world, settings, winner, change):
    from modules.debts.domain.balance_update import BalanceUpdateCommand
    from modules.debts.domain.balance_version import BalanceReason, BalanceSource
    from modules.debts.domain.debt import DebtStatus
    from modules.debts.infrastructure.repositories.django_balance_repository import (
        DjangoBalanceRepository,
    )
    from modules.identity.infrastructure.django.models import Membership
    from modules.policy.application.version_commands import CreateVersionCommand
    from modules.policy.infrastructure.django.models import NegotiationPolicyVersion
    from modules.policy.infrastructure.repositories.django_policy_repository import (
        DjangoPolicyRepository,
        version_entity,
    )
    from modules.tenancy.application.tenant_context import TenantContext

    tenant, actor, session, _, offers, command, root = setup(world, settings)
    original = NegotiationPolicyVersion.objects.get(policy_id=root.id)
    Membership.objects.create(tenant_id=tenant.id, user_id=original.created_by_id, role="MANAGER")
    staff = TenantContext(tenant.id, original.created_by_id)
    if change == "publication":
        current = version_entity(original)
        draft = DjangoPolicyRepository().create_version(
            staff,
            root.id,
            CreateVersionCommand(1, current.terms, current.criteria, current.priority),
        )

    def modify():
        if change == "balance":
            return DjangoBalanceRepository().apply_update(
                staff,
                session.debt_id,
                BalanceUpdateCommand(
                    1,
                    uuid4().hex,
                    DebtStatus.OPEN,
                    Decimal("100"),
                    BalanceSource.MANUAL,
                    BalanceReason.BALANCE_CORRECTION,
                ),
            )
        return DjangoPolicyRepository().publish_version(staff, root.id, draft.id)

    def counter():
        return GenerateCounterOffer(offers).execute(actor, command)

    _first, _second = locked_race(
        tenant,
        counter if winner == "counter" else modify,
        modify if winner == "counter" else counter,
        first_is_counter=winner == "counter",
    )
    assert OfferRevision.objects.count() == 2
    latest = OfferRevision.objects.order_by("-version").first()
    if change == "balance":
        assert latest.balance_version == (1 if winner == "counter" else 2)
    else:
        assert latest.policy_version_id == (original.id if winner == "counter" else draft.id)
    current = offers.current(actor, session.id)
    assert current["status"] == ("STALE" if winner == "counter" else "CURRENT")


def test_concurrent_counter_same_key_replays_without_duplicate_revision(world, settings):
    tenant, actor, _, _, offers, command, _ = setup(world, settings)
    first, second = locked_race(
        tenant,
        lambda: GenerateCounterOffer(offers).execute(actor, command),
        lambda: GenerateCounterOffer(offers).execute(actor, command),
    )
    assert first["id"] == second["id"] and second["replayed"]
    assert OfferRevision.objects.count() == 2


def test_unrelated_tenant_progresses_while_first_tenant_is_locked(world):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    first, second, _first_customer, _, second_customer = world
    row = debt(second, second_customer)
    actor = context(second, second_customer)

    def worker():
        try:
            return StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4())
        finally:
            connections.close_all()

    with ThreadPoolExecutor(1) as pool:
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=first.id)
            result = pool.submit(worker).result(timeout=10)
            assert result.session.tenant_id == second.id


@pytest.mark.parametrize("winner", ["counter", "expire"])
def test_generation_expiration_both_commit_orders(world, settings, winner):
    from datetime import timedelta

    tenant, actor, session, _, _, command, _ = setup(world, settings)
    expires = session.expires_at
    before = DjangoOfferRepository(
        TestAgreementLookup(), lambda: expires - timedelta(microseconds=1)
    )
    after = DjangoSessionRepository(lambda: expires)

    def counter():
        return attempt(
            lambda: GenerateCounterOffer(
                before
                if winner == "counter"
                else DjangoOfferRepository(TestAgreementLookup(), lambda: expires)
            ).execute(actor, command)
        )

    def expire():
        return attempt(
            lambda: CloseNegotiation(after).execute(
                actor, session.id, command.expected_session_version, uuid4()
            )
        )

    _first, second = locked_race(
        tenant,
        counter if winner == "counter" else expire,
        expire if winner == "counter" else counter,
        first_is_counter=winner == "counter",
    )
    assert second == "version_conflict"
    if winner == "counter":
        current = NegotiationSession.objects.get(id=session.id)
        CloseNegotiation(after).execute(actor, session.id, current.version, uuid4())
    assert NegotiationSession.objects.get(id=session.id).status == "EXPIRED"
    assert NegotiationEvent.objects.filter(kind="SESSION_EXPIRED").count() == 1
