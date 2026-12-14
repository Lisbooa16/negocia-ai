from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Consent
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationSession
from tests.integration.agreements.test_formalization import assert_empty, setup

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "component", ["Consent", "Installment", "OutboxEvent", "AgreementEvent", "audit"]
)
def test_commit_rejects_missing_components(world, component):
    repo, actor, cmd, *_ = setup(world)
    path = (
        "modules.agreements.infrastructure.repository.consumer_event"
        if component == "audit"
        else f"modules.agreements.infrastructure.repository.{component}.objects."
        + ("bulk_create" if component == "Installment" else "create")
    )
    # Fault injection omits the write entirely: the real PostgreSQL commit guard decides.
    with patch(path, return_value=None):
        with pytest.raises((IntegrityError, NegotiationError)):
            repo.accept(actor, cmd)
    assert_empty()


def test_partial_unique_index_and_incomplete_transition_sql(world):
    repo, actor, cmd, *_ = setup(world)
    repo.accept(actor, cmd)
    row = Agreement.objects.values().get()
    row.update(id=uuid4(), session_id=uuid4(), option_id=uuid4(), consent_id=uuid4())
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        Agreement.objects.create(**row)
    assert error.value.__cause__.diag.constraint_name == "agr_one_blocking_debt"
    with pytest.raises(IntegrityError), transaction.atomic():
        Agreement.objects.update(status="ACTIVE", version=2)
    assert Agreement.objects.get().status == "PENDING_PAYMENT"


@pytest.mark.parametrize("change", ["hash", "financial", "schema", "schedule"])
def test_corruption_fails_closed_without_repair(world, change):
    repo, actor, cmd, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    original = Consent.objects.values().get()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE agreements_consent DISABLE TRIGGER USER")
        consent = Consent.objects.get()
        if change == "hash":
            consent.terms_hash = "b" * 64
        else:
            consent.terms = {**consent.terms}
            if change == "financial":
                consent.terms["exact_total"] = "1.00"
            elif change == "schema":
                consent.terms["schema_version"] = 2
            else:
                consent.terms["payments"] = []
        consent.save()
        with pytest.raises(NegotiationError):
            repo.get(actor, aid, receipt=True)
        transaction.set_rollback(True)
    assert Consent.objects.values().get() == original


@pytest.mark.parametrize("change", ["session", "offer", "date", "policy", "balance", "tenant"])
def test_revalidation_rejects_stale_acceptance(world, change):
    repo, actor, cmd, debt, _, root, _ = setup(world)
    if change == "session":
        repo.clock = lambda: NegotiationSession.objects.get().expires_at
        repo.offers.clock = repo.clock
    elif change == "offer":
        repo.clock = lambda: timezone.now() + timedelta(days=2)
        repo.offers.clock = repo.clock
    elif change == "date":
        repo.clock = lambda: timezone.now() + timedelta(days=1)
        repo.offers.clock = repo.clock
    elif change == "policy":
        root.enabled = False
        root.save()
    elif change == "balance":
        # Simulate divergent financial projection: fail closed, never repair.
        type(debt).objects.filter(id=debt.id).update(outstanding_amount=Decimal("121"))
    else:
        debt.tenant.status = "SUSPENDED"
        debt.tenant.save()
    with pytest.raises((NegotiationError, ConsumerAccessError)):
        repo.accept(actor, cmd)
    assert_empty()


def test_wrong_revision_and_option_do_not_authorize(world):
    repo, actor, cmd, *_ = setup(world)
    for malformed in (
        replace(cmd, offer_revision_id=uuid4()),
        replace(cmd, offer_option_id=uuid4()),
    ):
        with pytest.raises(ConsumerAccessError, match="not_found"):
            repo.accept(actor, malformed)
    assert_empty()


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "customer_id",
        "debt_id",
        "contract_id",
        "revision_id",
        "option_id",
        "policy_version_id",
    ],
)
def test_compound_foreign_keys_reject_forged_scope(world, field):
    _, actor, cmd, debt, presented, *_ = setup(world)
    t = presented["terms"]
    now = timezone.now()
    values = dict(
        tenant_id=actor.principal.tenant_id,
        customer_id=actor.principal.customer_id,
        creditor_id=debt.creditor_id,
        debt_id=debt.id,
        contract_id=debt.contract_id,
        session_id=cmd.session_id,
        revision_id=cmd.offer_revision_id,
        option_id=cmd.offer_option_id,
        consent_id=uuid4(),
        policy_id=UUID(t["policy_id"]),
        policy_version_id=UUID(t["policy_version_id"]),
        balance_version=1,
        exact_total=Decimal(t["exact_total"]),
        payable_total=Decimal(t["payable_total"]),
        conversion_adjustment=Decimal(t["conversion_adjustment"]),
        terms_hash=cmd.terms_hash,
        created_at=now,
        updated_at=now,
    )
    values[field] = uuid4()
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        Agreement.objects.create(**values)
    assert error.value.__cause__.sqlstate == "23503"
    assert_empty()


def test_acceptance_expiring_during_persistence_rolls_back(world):
    repo, actor, cmd, _, presented, *_ = setup(world)
    initial = timezone.now()
    from datetime import datetime

    times = iter((initial, datetime.fromisoformat(presented["terms"]["expires_at"])))
    repo.clock = lambda: next(times)
    with pytest.raises(NegotiationError, match="offer_expired"):
        repo.accept(actor, cmd)
    assert_empty()
