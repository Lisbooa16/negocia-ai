from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import connection, transaction
from django.utils import timezone

from modules.agreements.application.ports import AcceptOffer
from modules.agreements.domain.consent import AgreementTerms
from modules.agreements.domain.lifecycle import AgreementStatus
from modules.agreements.infrastructure.django.models import (
    Agreement,
    AgreementEvent,
    Consent,
    Installment,
)
from modules.agreements.infrastructure.lifecycle import (
    DjangoAgreementLifecycle,
    UnavailableTransitionAuthority,
)
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import OfferOption
from tests.integration.agreements.test_formalization import assert_empty, setup
from tests.integration.agreements.test_lifecycle import SyntheticPaymentAuthority

pytestmark = pytest.mark.django_db(transaction=True)


def test_application_acceptance_reauthenticates_and_replays(world):
    repo, actor, cmd, _, presented, *_ = setup(world)
    service = AcceptOffer(repo)
    with pytest.raises(ConsumerAccessError):
        service.execute(SimpleNamespace(principal=actor.principal), cmd)
    assert_empty()
    result = service.execute(actor, cmd)
    assert result["receipt"]["terms"] == presented["terms"]
    assert service.execute(actor, cmd)["replayed"]
    assert Agreement.objects.count() == Consent.objects.count() == 1


def test_credential_cannot_authorize_a_forged_principal(world):
    repo, actor, cmd, *_ = setup(world)
    forged = ConsumerContext(replace(actor.principal, customer_id=world[3].id), actor.credential)
    with pytest.raises(ConsumerAccessError):
        repo.accept(forged, cmd)
    assert_empty()


@pytest.mark.parametrize("operation", ["missing_session", "hidden_debt", "command_type", "id_type"])
def test_direct_boundaries_fail_closed(world, operation):
    repo, actor, cmd, debt, *_ = setup(world)
    if operation == "hidden_debt":
        portfolio = debt.portfolio
        portfolio.status = "INACTIVE"
        portfolio.save()

    def call():
        if operation == "missing_session":
            return repo.terms(actor, uuid4(), cmd.offer_revision_id, cmd.offer_option_id)
        if operation == "hidden_debt":
            return repo.accept(actor, cmd)
        if operation == "command_type":
            return repo.accept(actor, {})
        return repo.get(actor, str(uuid4()))

    with pytest.raises((ConsumerAccessError, NegotiationError)):
        call()
    assert_empty()


@pytest.mark.parametrize("operation", ["terms", "receipt", "replay"])
def test_sensitive_reads_and_replay_require_audit(world, operation):
    repo, actor, cmd, *_ = setup(world)
    if operation != "terms":
        aid = UUID(repo.accept(actor, cmd)["id"])
    before = list(AgreementEvent.objects.values())
    with patch(
        "modules.audit.infrastructure.service.DjangoAuditWriter.append",
        side_effect=AuditUnavailableError(),
    ):
        with pytest.raises(AuditUnavailableError):
            if operation == "terms":
                repo.terms(actor, cmd.session_id, cmd.offer_revision_id, cmd.offer_option_id)
            elif operation == "receipt":
                repo.get(actor, aid, receipt=True)
            else:
                repo.accept(actor, cmd)
    assert list(AgreementEvent.objects.values()) == before
    assert Agreement.objects.count() == (0 if operation == "terms" else 1)


@pytest.mark.parametrize(
    "corruption", ["missing_consent", "payment_date", "terms_scope", "option_snapshot"]
)
def test_corrupted_financial_or_historical_state_is_not_reconstructed(world, corruption):
    repo, actor, cmd, *_ = setup(world)
    if corruption == "option_snapshot":
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("ALTER TABLE negotiation_offeroption DISABLE TRIGGER USER")
            OfferOption.objects.filter(id=cmd.offer_option_id).update(
                snapshot={"schema": 1, "financial": {}}
            )
            with pytest.raises(NegotiationError) as error:
                repo.accept(actor, cmd)
            assert error.value.status == 503
            assert_empty()
            transaction.set_rollback(True)
        return
    aid = UUID(repo.accept(actor, cmd)["id"])
    before = repo.get(actor, aid, receipt=True)
    with transaction.atomic():
        with connection.cursor() as cursor:
            for table in ("consent", "installment", "agreement"):
                cursor.execute(f"ALTER TABLE agreements_{table} DISABLE TRIGGER USER")
        if corruption == "missing_consent":
            Consent.objects.all().delete()
        elif corruption == "payment_date":
            row = Installment.objects.order_by("sequence").first()
            Installment.objects.filter(id=row.id).update(due_date=row.due_date + timedelta(days=1))
        else:
            row = Consent.objects.get()
            terms = replace(AgreementTerms.restore(row.terms), customer_id=uuid4())
            row.terms, row.terms_hash = terms.payload(), terms.digest()
            row.save()
            Agreement.objects.filter(id=aid).update(terms_hash=terms.digest())
        with pytest.raises(NegotiationError) as error:
            repo.get(actor, aid, receipt=True)
        assert error.value.code == "agreement_state_unavailable"
        transaction.set_rollback(True)
    assert repo.get(actor, aid, receipt=True) == before


def test_regressive_clock_at_commit_rolls_back_every_component(world):
    repo, actor, cmd, *_ = setup(world)
    now = timezone.now()
    times = iter((now, now - timedelta(microseconds=1)))
    repo.clock = lambda: next(times)
    with pytest.raises(NegotiationError, match="invalid_clock"):
        repo.accept(actor, cmd)
    assert_empty()


@pytest.mark.parametrize("rejection", ["version", "target", "actor", "missing", "tenant"])
def test_transition_authority_and_replay_preconditions(world, rejection):
    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    authority = SyntheticPaymentAuthority()
    lifecycle = DjangoAgreementLifecycle(authority)
    if rejection in {"version", "target"}:
        key = uuid4()
        original = lifecycle.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, key)
        with pytest.raises(NegotiationError, match="idempotency_conflict"):
            lifecycle.transition(
                debt.tenant_id,
                aid,
                AgreementStatus.ACTIVE if rejection == "target" else AgreementStatus.SETTLED,
                2 if rejection == "version" else 1,
                key,
            )
        assert AgreementEvent.objects.get(sequence=2).id == UUID(original["event_id"])
    else:
        if rejection == "actor":
            authority.authorize = lambda *_: "unverified"
        elif rejection == "missing":
            aid = uuid4()
        else:
            tenant = debt.tenant
            tenant.status = "SUSPENDED"
            tenant.save()
        with pytest.raises(NegotiationError):
            lifecycle.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4())
        assert AgreementEvent.objects.count() == Agreement.objects.get().version == 1


@pytest.mark.parametrize(
    "expected,target", [(True, AgreementStatus.ACTIVE), (0, AgreementStatus.ACTIVE), (1, "ACTIVE")]
)
def test_invalid_transition_command_is_rejected_before_authority(expected, target):
    with pytest.raises(NegotiationError, match="invalid_request"):
        DjangoAgreementLifecycle().transition(uuid4(), uuid4(), target, expected, uuid4())


def test_missing_payment_evidence_provider_fails_closed():
    with pytest.raises(NegotiationError, match="evidence_unavailable"):
        UnavailableTransitionAuthority().evidence(uuid4(), uuid4())
