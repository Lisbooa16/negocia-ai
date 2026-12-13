from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import IntegrityError, connection, transaction

from modules.agreements.domain.consent import AcceptOfferCommand
from modules.agreements.infrastructure.django.models import (
    Agreement,
    AgreementCommand,
    AgreementEvent,
    Consent,
    Installment,
    OutboxEvent,
)
from modules.agreements.infrastructure.repository import (
    DjangoActiveAgreementLookup,
    DjangoAgreementRepository,
)
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.negotiation.application.eligibility import AgreementState
from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationEvent, NegotiationSession
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import SyntheticAuthority, debt
from tests.integration.negotiation.test_eligibility import published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def setup(world, *, mode="INSTALLMENTS", amount="120", **policy):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer, outstanding_amount=Decimal(amount))
    root, version = published_policy(row, **policy)
    actor = context(tenant, customer)
    session = DjangoSessionRepository().start(actor, row.id, uuid4()).session
    initial = DjangoOfferRepository().initial(actor, GenerateInitialCommand(session.id, 1, uuid4()))
    option = next(x for x in initial["options"] if x["mode"] == mode)
    repository = DjangoAgreementRepository()
    presentation = repository.terms(actor, session.id, UUID(initial["id"]), UUID(option["id"]))
    command = AcceptOfferCommand(
        session.id,
        initial["session_version"],
        UUID(initial["id"]),
        UUID(option["id"]),
        1,
        presentation["terms_hash"],
        True,
        uuid4(),
    )
    return repository, actor, command, row, presentation, root, version


def assert_empty():
    for model in (Agreement, AgreementCommand, AgreementEvent, Consent, Installment, OutboxEvent):
        assert model.objects.count() == 0
    assert not NegotiationEvent.objects.filter(
        kind__in=["OFFER_ACCEPTED", "AGREEMENT_CREATED"]
    ).exists()
    assert NegotiationSession.objects.get().status == "OFFER_GENERATED"


@pytest.mark.parametrize("mode", ["CASH", "INSTALLMENTS"])
def test_formalization_atomic_and_immutable_receipt(world, mode):
    repo, actor, cmd, row, presented, root, _ = setup(world, mode=mode)
    result = repo.accept(actor, cmd)
    assert result["status"] == "PENDING_PAYMENT"
    assert result["receipt"]["terms"] == presented["terms"]
    assert result["receipt"]["terms_hash"] == presented["terms_hash"]
    assert Agreement.objects.count() == Consent.objects.count() == OutboxEvent.objects.count() == 1
    assert sum(Installment.objects.values_list("amount", flat=True)) == Decimal(
        presented["terms"]["payable_total"]
    )
    assert list(NegotiationEvent.objects.order_by("seq").values_list("kind", flat=True))[-2:] == [
        "OFFER_ACCEPTED",
        "AGREEMENT_CREATED",
    ]
    session = NegotiationSession.objects.get()
    assert (
        session.status == "AGREEMENT_CREATED"
        and session.version == cmd.expected_session_version + 2
    )
    renewed = context(row.tenant, row.contract.customer)
    root.enabled = False
    root.save()
    before = list(AgreementEvent.objects.values())
    replay = repo.accept(renewed, cmd)
    assert replay["replayed"] and replay["id"] == result["id"]
    assert replay["receipt"] == result["receipt"]
    assert list(AgreementEvent.objects.values()) == before
    assert repo.get(renewed, UUID(result["id"]), receipt=True) == result["receipt"]
    with pytest.raises(NegotiationError, match="idempotency_conflict"):
        repo.accept(renewed, replace(cmd, terms_hash="b" * 64))


@pytest.mark.parametrize("failure", ["consent", "installments", "outbox", "audit", "event"])
def test_full_rollback(world, failure):
    repo, actor, cmd, *_ = setup(world)
    paths = {
        "consent": "modules.agreements.infrastructure.repository.Consent.objects.create",
        "installments": "modules.agreements.infrastructure.repository.Installment.objects.bulk_create",
        "outbox": "modules.agreements.infrastructure.repository.OutboxEvent.objects.create",
        "audit": "modules.agreements.infrastructure.repository.consumer_event",
        "event": "modules.agreements.infrastructure.repository.AgreementEvent.objects.create",
    }
    with patch(paths[failure], side_effect=AuditUnavailableError()):
        with pytest.raises(AuditUnavailableError):
            repo.accept(actor, cmd)
    assert_empty()
    assert repo.accept(actor, cmd)["replayed"] is False


def test_hash_mismatch_and_duplicate_different_key(world):
    repo, actor, cmd, *_ = setup(world)
    with pytest.raises(NegotiationError, match="terms_conflict"):
        repo.accept(actor, replace(cmd, terms_hash="b" * 64))
    assert_empty()
    repo.accept(actor, cmd)
    with pytest.raises(NegotiationError):
        repo.accept(actor, replace(cmd, idempotency_key=uuid4()))
    assert Agreement.objects.count() == 1


@pytest.mark.parametrize("other", ["same_tenant", "other_tenant"])
def test_isolation_and_historical_ownership(world, other):
    repo, actor, cmd, *_ = setup(world)
    result = repo.accept(actor, cmd)
    a, b, _, a2, b1 = world
    foreign = context(a, a2) if other == "same_tenant" else context(b, b1)
    with pytest.raises(ConsumerAccessError, match="not_found"):
        repo.get(foreign, UUID(result["id"]), receipt=True)
    with pytest.raises(ConsumerAccessError, match="not_found"):
        repo.accept(foreign, cmd)


@pytest.mark.parametrize("resource", ["grant", "verification"])
def test_revocation_blocks_replay_and_receipt(world, resource):
    repo, actor, cmd, *_ = setup(world)
    result = repo.accept(actor, cmd)
    DjangoConsumerAccessStore(SyntheticAuthority()).revoke(
        actor.principal.tenant_id,
        actor.principal.grant_id if resource == "grant" else actor.principal.verification_id,
        resource,
    )
    with pytest.raises(ConsumerAccessError):
        repo.accept(actor, cmd)
    with pytest.raises(ConsumerAccessError):
        repo.get(actor, UUID(result["id"]), receipt=True)


@pytest.mark.parametrize(
    "model,field,value",
    [
        (Consent, "terms_hash", "b" * 64),
        (Installment, "amount", Decimal("999")),
        (OutboxEvent, "payload", {}),
        (AgreementCommand, "intent", "b" * 64),
        (AgreementEvent, "reason", "CANCELLATION_APPROVED"),
        (Agreement, "payable_total", Decimal("999")),
    ],
)
def test_sql_immutable(world, model, field, value):
    repo, actor, cmd, *_ = setup(world)
    repo.accept(actor, cmd)
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.update(**{field: value})
    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.all().delete()


def test_gate_real_and_failure_closed(world):
    repo, actor, cmd, row, *_ = setup(world)
    lookup = DjangoActiveAgreementLookup()
    assert lookup.lookup(row.tenant_id, row.id) is AgreementState.UNAVAILABLE
    with transaction.atomic():
        assert lookup.lookup(row.tenant_id, row.id) is AgreementState.NONE
    repo.accept(actor, cmd)
    with transaction.atomic():
        assert lookup.lookup(row.tenant_id, row.id) is AgreementState.ACTIVE
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE agreements_agreement RENAME TO agr_temporarily_unavailable")
        try:
            assert lookup.lookup(row.tenant_id, row.id) is AgreementState.UNAVAILABLE
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    "ALTER TABLE agr_temporarily_unavailable RENAME TO agreements_agreement"
                )


@pytest.mark.parametrize(
    "amount,pct,exact,payable,adjustment",
    [
        ("86.30", "98.54", "1.25998", "1.26", "0.00002"),
        ("2.00", "37.29", "1.2542", "1.25", "-0.0042"),
    ],
)
def test_subcent_precision_preserved(world, amount, pct, exact, payable, adjustment):
    repo, actor, cmd, _, presented, *_ = setup(
        world,
        mode="CASH",
        amount=amount,
        discount_initial_pct=Decimal(pct),
        discount_max_pct=Decimal(pct),
    )
    result = repo.accept(actor, cmd)
    assert result["receipt"]["terms"] == presented["terms"]
    agreement = Agreement.objects.get()
    assert agreement.exact_total == Decimal(exact)
    assert agreement.payable_total == Decimal(payable)
    assert agreement.conversion_adjustment == Decimal(adjustment)


def test_historical_receipt_after_debt_closure_and_creditor_change(world):
    from modules.debts.domain.balance_update import BalanceUpdateCommand
    from modules.debts.domain.balance_version import BalanceReason, BalanceSource
    from modules.debts.domain.debt import DebtStatus
    from modules.debts.infrastructure.repositories.django_balance_repository import (
        DjangoBalanceRepository,
    )
    from modules.identity.infrastructure.django.models import Membership
    from modules.tenancy.application.tenant_context import TenantContext

    repo, actor, cmd, debt, _, root, policy = setup(world)
    result = repo.accept(actor, cmd)
    Membership.objects.create(
        tenant_id=debt.tenant_id, user_id=policy.created_by_id, role="MANAGER"
    )
    DjangoBalanceRepository().apply_update(
        TenantContext(debt.tenant_id, policy.created_by_id),
        debt.id,
        BalanceUpdateCommand(
            1,
            uuid4().hex,
            DebtStatus.CANCELLED,
            None,
            BalanceSource.MANUAL,
            BalanceReason.INVALID_DEBT,
        ),
    )
    creditor = debt.creditor
    creditor.display_name = "Credor renomeado depois do aceite"
    creditor.save()
    root.enabled = False
    root.save()
    renewed = context(debt.tenant, debt.contract.customer)
    assert repo.get(renewed, UUID(result["id"]), receipt=True) == result["receipt"]
    assert repo.accept(renewed, cmd)["receipt"] == result["receipt"]
