from uuid import UUID, uuid4

import pytest

from modules.agreements.domain.lifecycle import (
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.agreements.infrastructure.django.models import Agreement, AgreementEvent
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.negotiation.domain.session import NegotiationError
from tests.integration.agreements.test_formalization import setup

pytestmark = pytest.mark.django_db(transaction=True)


class SyntheticPaymentAuthority:
    """Only test composition can supply reconciled facts in NEG-7."""

    def authorize(self, tenant_id, agreement_id):
        self.tenant, self.agreement = tenant_id, agreement_id
        return UUID("00000000-0000-0000-0000-000000000001")

    def evidence(self, tenant_id, agreement_id, expected, target, now):
        assert (tenant_id, agreement_id) == (self.tenant, self.agreement)
        return TransitionEvidence(
            tenant_id,
            agreement_id,
            expected,
            target,
            TransitionReason.FULL_SETTLEMENT_CONFIRMED,
            uuid4(),
            now,
            True,
        )


def test_transition_replay_and_historical_receipt(world):
    repo, actor, cmd, debt, *_ = setup(world, mode="CASH")
    result = repo.accept(actor, cmd)
    aid = UUID(result["id"])
    before = repo.get(actor, aid, receipt=True)
    with pytest.raises(NegotiationError, match="transition_authority_unavailable"):
        DjangoAgreementLifecycle().transition(
            debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4()
        )
    service = DjangoAgreementLifecycle(SyntheticPaymentAuthority())
    key = uuid4()
    changed = service.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, key)
    assert changed["version"] == 2 and changed["status"] == "SETTLED"
    assert service.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, key)["replayed"]
    assert AgreementEvent.objects.count() == 2
    assert Agreement.objects.get().version == 2
    assert repo.get(actor, aid, receipt=True) == before
    assert repo.accept(actor, cmd)["receipt"] == before
    debt.refresh_from_db()
    assert debt.status == "OPEN" and debt.outstanding_amount == 120
    with pytest.raises(NegotiationError, match="invalid_transition"):
        service.transition(debt.tenant_id, aid, AgreementStatus.ACTIVE, 2, uuid4())


def test_transition_rollback_on_audit_failure(world, monkeypatch):
    from modules.audit.domain.exceptions import AuditUnavailableError

    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])

    def fail(*args, **kwargs):
        raise AuditUnavailableError()

    monkeypatch.setattr("modules.agreements.infrastructure.lifecycle.record", fail)
    with pytest.raises(AuditUnavailableError):
        DjangoAgreementLifecycle(SyntheticPaymentAuthority()).transition(
            debt.tenant_id, aid, AgreementStatus.SETTLED, 1, uuid4()
        )
    assert Agreement.objects.get().version == 1
    assert AgreementEvent.objects.count() == 1


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_transition_expected_version_and_replay(world, same_key):
    from tests.integration.agreements.test_agreement_concurrency import attempt
    from tests.integration.negotiation.test_ordered_races import locked_race

    repo, actor, cmd, debt, *_ = setup(world)
    aid = UUID(repo.accept(actor, cmd)["id"])
    service = DjangoAgreementLifecycle(SyntheticPaymentAuthority())
    key = uuid4()
    first, second = locked_race(
        debt.tenant,
        lambda: service.transition(debt.tenant_id, aid, AgreementStatus.SETTLED, 1, key),
        lambda: attempt(
            lambda: service.transition(
                debt.tenant_id, aid, AgreementStatus.SETTLED, 1, key if same_key else uuid4()
            )
        ),
        first_is_counter=False,
    )
    assert first["version"] == 2
    assert (second["replayed"] is True) if same_key else second == "version_conflict"
    assert AgreementEvent.objects.count() == 2
    assert Agreement.objects.get().version == 2
