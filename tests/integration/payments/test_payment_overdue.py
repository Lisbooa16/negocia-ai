from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, Installment
from modules.agreements.infrastructure.repository import DjangoAgreementRepository
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import initialize, locked_agreement
from modules.payments.infrastructure.django.models import (
    ApprovedTolerance,
    InstallmentPaymentState,
    PaymentCharge,
    PaymentEvent,
)
from modules.payments.infrastructure.overdue import DjangoOverdue
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


def initialize_states(actor, aid):
    with DjangoAgreementRepository().authenticated(actor) as auth:
        initialize(locked_agreement(auth.principal.tenant_id, aid))


def approve(config, aid):
    return ApprovedTolerance.objects.create(
        tenant_id=config.tenant_id,
        agreement_id=aid,
        rule_id=uuid4(),
        rule_version=uuid4(),
        approved_by="synthetic-approval",
        effective_from=timezone.now().date() - timedelta(days=1),
        effective_until=timezone.now().date() + timedelta(days=800),
        grace_days=0,
        inclusive=False,
        created_at=timezone.now(),
    )


def after_due(installment):
    return datetime.combine(installment.due_date + timedelta(days=1), time(12), UTC)


def test_absent_policy_never_marks_overdue(world):
    _, actor, aid, installment, _, _, _ = arrange(world)
    initialize_states(actor, aid)
    with pytest.raises(PaymentError, match="tolerance_policy_unavailable"):
        DjangoOverdue(lambda: after_due(installment)).process(
            InstallmentPaymentState.objects.get().id
        )
    assert InstallmentPaymentState.objects.get().status == "PENDING"


def test_overdue_idempotent_rule_and_late_payment_settles(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    initialize_states(actor, aid)
    policy = approve(config, aid)
    now = after_due(installment)
    worker = DjangoOverdue(lambda: now)
    sid = InstallmentPaymentState.objects.get().id
    assert worker.process(sid) == "OVERDUE"
    assert worker.process(sid) == "INELIGIBLE"
    state = InstallmentPaymentState.objects.get()
    assert state.rule_version == policy.rule_version and state.version == 2
    assert PaymentEvent.objects.filter(event_type="InstallmentOverdue").count() == 1
    assert Agreement.objects.get(id=aid).status == "OVERDUE"
    charges.clock = lambda: now + timedelta(seconds=1)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox(lambda: now + timedelta(seconds=2))
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert InstallmentPaymentState.objects.get().status == "PAID"
    assert worker.process(sid) == "INELIGIBLE"
    assert Agreement.objects.get(id=aid).status == "SETTLED"


def test_ambiguous_charge_defers_overdue(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.reserve(actor, aid, installment.id, uuid4())
    approve(config, aid)
    worker = DjangoOverdue(lambda: after_due(installment))
    assert worker.process(InstallmentPaymentState.objects.get().id) == "RECONCILIATION_REQUIRED"
    assert InstallmentPaymentState.objects.get().status == "PENDING"


def test_rollback_overdue_audit_and_batch_recovery(world, monkeypatch):
    from modules.audit.domain.exceptions import AuditUnavailableError

    _, actor, aid, installment, config, _, _ = arrange(world)
    initialize_states(actor, aid)
    approve(config, aid)
    worker = DjangoOverdue(lambda: after_due(installment))

    def fail(*args, **kwargs):
        raise AuditUnavailableError()

    with monkeypatch.context() as patch:
        patch.setattr("modules.payments.infrastructure.overdue.audit", fail)
        with pytest.raises(AuditUnavailableError):
            worker.batch()
    assert InstallmentPaymentState.objects.get().status == "PENDING"
    assert Agreement.objects.get().status == "PENDING_PAYMENT"
    assert worker.batch()["counts"] == {"OVERDUE": 1}


def test_remaining_overdue_obligation_prevents_regularization(world):
    _, actor, aid, first, config, _, charges = arrange(world, mode="INSTALLMENTS")
    initialize_states(actor, aid)
    approve(config, aid)
    second = Installment.objects.filter(agreement_id=aid).order_by("sequence")[1]
    now = after_due(second)
    worker = DjangoOverdue(lambda: now)
    result = worker.batch()
    assert result["counts"]["OVERDUE"] >= 2
    charges.clock = lambda: now + timedelta(seconds=1)
    charges.create(actor, aid, first.id, uuid4())
    inbox = DjangoPaymentInbox(lambda: now + timedelta(seconds=2))
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert Agreement.objects.get(id=aid).status == "OVERDUE"
    assert InstallmentPaymentState.objects.filter(status="OVERDUE").exists()


def test_later_overdue_event_uses_agreement_version_after_regularization(world):
    from modules.payments.infrastructure.django.models import PaymentOutbox

    _, actor, aid, first, config, _, charges = arrange(world, mode="INSTALLMENTS")
    initialize_states(actor, aid)
    approve(config, aid)
    first_day = after_due(first)
    first_state = InstallmentPaymentState.objects.get(installment_id=first.id)
    assert DjangoOverdue(lambda: first_day).process(first_state.id) == "OVERDUE"
    charges.clock = lambda: first_day + timedelta(seconds=1)
    charges.create(actor, aid, first.id, uuid4())
    inbox = DjangoPaymentInbox(lambda: first_day + timedelta(seconds=2))
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert Agreement.objects.get(id=aid).status == "ACTIVE"
    second = Installment.objects.filter(agreement_id=aid).order_by("sequence")[1]
    state = InstallmentPaymentState.objects.get(installment_id=second.id)
    assert DjangoOverdue(lambda: after_due(second)).process(state.id) == "OVERDUE"
    agreement = Agreement.objects.get(id=aid)
    event = PaymentEvent.objects.get(event_type="InstallmentOverdue", reference_id=second.id)
    envelope = PaymentOutbox.objects.get(event_id=event.id)
    assert agreement.version == 4
    assert envelope.aggregate_id == agreement.id and envelope.aggregate_version == agreement.version
