from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import connections, transaction
from django.utils import timezone

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.negotiation.application.eligibility import AgreementState
from modules.negotiation.application.sessions import CloseNegotiation
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure import offers as adapter
from modules.negotiation.infrastructure.django.models import (
    NegotiationCommand,
    NegotiationEvent,
    OfferRevision,
)
from tests.integration.consumer_access.conftest import SyntheticAuthority
from tests.integration.negotiation.test_ordered_races import setup

pytestmark = pytest.mark.django_db(transaction=True)


def independently(call):
    def worker():
        try:
            return call()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(worker).result(15)


def financial_writer(tenant, session, root, change):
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

    original = NegotiationPolicyVersion.objects.get(policy_id=root.id)
    Membership.objects.create(tenant_id=tenant.id, user_id=original.created_by_id, role="MANAGER")
    staff = TenantContext(tenant.id, original.created_by_id)
    if change == "balance":
        return lambda: DjangoBalanceRepository().apply_update(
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
    current = version_entity(original)
    repository = DjangoPolicyRepository()
    draft = repository.create_version(
        staff, root.id, CreateVersionCommand(1, current.terms, current.criteria, current.priority)
    )
    return lambda: repository.publish_version(staff, root.id, draft.id)


@pytest.mark.parametrize(
    "change,code",
    [
        ("balance", "version_conflict"),
        ("publication", "version_conflict"),
        ("close", "version_conflict"),
        ("grant", "invalid_credentials"),
        ("verification", "invalid_credentials"),
        ("tenant", "invalid_credentials"),
        ("policy", "no_applicable_policy"),
        ("agreement", "active_agreement"),
        ("agreement_unavailable", "agreement_check_unavailable"),
    ],
)
def test_changes_commit_while_counter_computes_and_result_is_discarded(
    world, settings, monkeypatch, change, code
):
    tenant, actor, session, sessions, repo, command, root = setup(world, settings)
    if change in ("balance", "publication"):
        modify = financial_writer(tenant, session, root, change)
    elif change == "close":

        def modify():
            return CloseNegotiation(sessions).execute(
                actor, session.id, command.expected_session_version, uuid4()
            )
    elif change in ("grant", "verification"):
        resource = (
            actor.principal.grant_id if change == "grant" else actor.principal.verification_id
        )

        def modify():
            return DjangoConsumerAccessStore(SyntheticAuthority()).revoke(
                tenant.id, resource, change
            )
    elif change == "tenant":

        def modify():
            tenant.status = "SUSPENDED"
            tenant.save()
    elif change == "policy":

        def modify():
            from modules.tenancy.infrastructure.django.models import Tenant

            with transaction.atomic():
                Tenant.objects.select_for_update().get(id=tenant.id)
                root.enabled = False
                root.save()
    else:

        def modify():
            repo.agreements.state = (
                AgreementState.ACTIVE if change == "agreement" else AgreementState.UNAVAILABLE
            )

    calculate = adapter.counteroffer

    def compute(*args):
        assert transaction.get_autocommit()
        independently(modify)
        return calculate(*args)

    monkeypatch.setattr(adapter, "counteroffer", compute)
    with pytest.raises((NegotiationError, ConsumerAccessError), match=code):
        repo.counter(actor, command)
    assert OfferRevision.objects.count() == 1
    assert not NegotiationCommand.objects.filter(operation="COUNTER").exists()
    assert not NegotiationEvent.objects.filter(kind="COUNTER_OFFER_GENERATED").exists()


@pytest.mark.parametrize(
    "change,code",
    [
        ("session_expiry", "session_expired"),
        ("offer_expiry", "offer_expired"),
        ("business_date", "version_conflict"),
        ("backward", "invalid_clock"),
    ],
)
def test_clock_changes_during_calculation(world, settings, monkeypatch, change, code):
    _, actor, session, _, repo, command, _ = setup(world, settings, offer_expiry_hours=1)
    now = timezone.now()
    if change == "session_expiry":
        later = session.expires_at
    elif change == "offer_expiry":
        now = now.replace(hour=12, minute=0, second=0) + timedelta(days=1)
        later = now + timedelta(hours=1)
    elif change == "business_date":
        later = now + timedelta(days=1)
    else:
        later = now - timedelta(microseconds=1)
    repo.clock = lambda: now
    calculate = adapter.counteroffer

    def compute(*args):
        repo.clock = lambda: later
        return calculate(*args)

    monkeypatch.setattr(adapter, "counteroffer", compute)
    with pytest.raises(NegotiationError, match=code):
        repo.counter(actor, command)
    assert OfferRevision.objects.count() == 1


@pytest.mark.parametrize("different_intent", [False, True])
def test_simultaneous_computations_recheck_idempotency(
    world, settings, monkeypatch, different_intent
):
    _, actor, _, _, repo, command, _ = setup(world, settings)
    barrier = Barrier(2)
    calculate = adapter.counteroffer

    def compute(*args):
        assert transaction.get_autocommit()
        barrier.wait(10)
        return calculate(*args)

    monkeypatch.setattr(adapter, "counteroffer", compute)
    other = (
        replace(command, budget=replace(command.budget, monthly=Decimal("61")))
        if different_intent
        else command
    )

    def run(cmd):
        try:
            return repo.counter(actor, cmd)
        except NegotiationError as error:
            return error.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run, cmd) for cmd in (command, other)]
        results = [f.result(20) for f in futures]
    assert OfferRevision.objects.count() == 2
    assert NegotiationCommand.objects.filter(operation="COUNTER").count() == 1
    assert NegotiationEvent.objects.filter(kind="COUNTER_OFFER_GENERATED").count() == 1
    if different_intent:
        assert "idempotency_conflict" in results
    else:
        assert results[0]["id"] == results[1]["id"]
        assert sorted(r["replayed"] for r in results) == [False, True]


def test_counter_commit_audit_failure_rolls_back_everything(world, settings, monkeypatch):
    _, actor, _, _, repo, command, _ = setup(world, settings)
    original = adapter.consumer_event

    def fail(action, *args):
        if action == "negotiation.offer.counter":
            raise AuditUnavailableError("unavailable")
        return original(action, *args)

    monkeypatch.setattr(adapter, "consumer_event", fail)
    with pytest.raises(AuditUnavailableError):
        repo.counter(actor, command)
    assert OfferRevision.objects.count() == 1
    assert not NegotiationCommand.objects.filter(operation="COUNTER").exists()
    assert not NegotiationEvent.objects.filter(kind="COUNTER_OFFER_GENERATED").exists()


def test_counter_rejects_ambient_transaction(world, settings):
    _, actor, _, _, repo, command, _ = setup(world, settings)
    with transaction.atomic(), pytest.raises(NegotiationError, match="counter_requires_autocommit"):
        repo.counter(actor, command)
    assert OfferRevision.objects.count() == 1
