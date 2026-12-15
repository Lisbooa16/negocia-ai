from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone

from modules.agreements.domain.lifecycle import (
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.payments.domain.contracts import EventKind, PaymentError
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentReconciliation,
    PaymentTransaction,
)
from modules.payments.infrastructure.overdue import DjangoOverdue
from modules.payments.infrastructure.reconciliation import (
    DjangoPaymentInbox,
)
from modules.payments.infrastructure.settlement import settlement_pending
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.integration.payments.test_flow import arrange, event_for
from tests.integration.payments.test_payment_overdue import after_due, approve, initialize_states

pytestmark = pytest.mark.django_db(transaction=True)


def test_partial_agreement_without_rule_does_not_activate_and_cannot_charge_paid_obligation(world):
    _, actor, aid, installment, config, _, charges = arrange(world, mode="INSTALLMENTS")
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert Agreement.objects.get().status == "PENDING_PAYMENT"
    with pytest.raises(PaymentError, match="installment_paid"):
        charges.reserve(actor, aid, installment.id, uuid4())


def test_regularization_only_after_last_overdue_obligation(world):
    from modules.agreements.infrastructure.django.models import AgreementEvent

    _, actor, aid, installment, config, _, charges = arrange(world, mode="INSTALLMENTS")
    initialize_states(actor, aid)
    policy = approve(config, aid)
    now = after_due(installment)
    assert (
        DjangoOverdue(lambda: now).process(
            InstallmentPaymentState.objects.get(installment_id=installment.id).id
        )
        == "OVERDUE"
    )
    charges.clock = lambda: now + timedelta(seconds=1)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox(lambda: now + timedelta(seconds=2))
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert Agreement.objects.get().status == "ACTIVE"
    assert (
        AgreementEvent.objects.filter(agreement_id=aid).latest("sequence").rule_version
        == policy.rule_version
    )


@pytest.mark.parametrize("kind", [EventKind.EXPIRED, EventKind.CANCELLED, EventKind.PENDING])
def test_nonfinancial_events_never_mark_obligation_paid(world, kind):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(replace(event_for(PaymentCharge.objects.get(), config), kind=kind)))
    assert not PaymentTransaction.objects.exists() and not PaymentAllocation.objects.exists()
    assert PaymentCharge.objects.get().status == (
        "PENDING" if kind is EventKind.PENDING else kind.value
    )


@pytest.mark.parametrize("mismatch", ["currency", "external_charge", "transaction_content"])
def test_incompatible_evidence_preserves_facts_without_new_allocation(world, mismatch):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    event = event_for(PaymentCharge.objects.get(), config)
    if mismatch == "transaction_content":
        inbox.process(inbox.receive(event))
        changed = replace(
            event, external_event_id=str(uuid4()), amount_cents=event.amount_cents + 1
        )
        expected = "TRANSACTION_IDENTITY_CONFLICT"
    elif mismatch == "currency":
        changed, expected = replace(event, currency="USD"), "CURRENCY_MISMATCH"
    else:
        changed, expected = (
            replace(event, external_charge_id="other-charge"),
            "CHARGE_IDENTITY_MISMATCH",
        )
    inbox.process(inbox.receive(changed))
    assert PaymentTransaction.objects.count() == 1
    assert PaymentReconciliation.objects.filter(reason=expected).exists()
    assert PaymentAllocation.objects.count() == (1 if mismatch == "transaction_content" else 0)


def test_rotation_keeps_original_configuration_and_recognizes_same_account(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    old = config.id
    config.id, config.version = uuid4(), 2
    config.save(force_insert=True)
    charge = PaymentCharge.objects.get()
    assert charge.configuration_id == old
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(charge, config)))
    assert (
        PaymentAllocation.objects.count() == 1
        and PaymentCharge.objects.get().configuration_id == old
    )


def test_confirmed_payment_for_terminal_agreement_remains_divergent(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())

    class Authority:
        def authorize(self, tenant_id, agreement_id):
            return uuid4()

        def evidence(self, tenant_id, agreement_id, expected, target, now):
            return TransitionEvidence(
                tenant_id,
                agreement_id,
                expected,
                target,
                TransitionReason.CANCELLATION_APPROVED,
                uuid4(),
                now,
                True,
                uuid4(),
            )

    DjangoAgreementLifecycle(Authority()).transition(
        config.tenant_id, aid, AgreementStatus.CANCELLED, 1, uuid4()
    )
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert PaymentTransaction.objects.count() == 1 and not PaymentAllocation.objects.exists()
    assert PaymentReconciliation.objects.get().reason == "TERMINAL_AGREEMENT"
    assert Agreement.objects.get().status == "CANCELLED"


def test_unresolved_partial_payment_blocks_later_exact_automatic_allocation(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    event = event_for(PaymentCharge.objects.get(), config)
    inbox.process(inbox.receive(replace(event, amount_cents=event.amount_cents - 1)))
    inbox.process(
        inbox.receive(
            replace(event, external_event_id=str(uuid4()), external_transaction_id=str(uuid4()))
        )
    )
    assert PaymentTransaction.objects.count() == 2 and not PaymentAllocation.objects.exists()
    assert PaymentReconciliation.objects.filter(reason="UNRESOLVED_DIVERGENCE").exists()
    with pytest.raises(PaymentError, match="financial_review_required"):
        charges.reserve(actor, aid, installment.id, uuid4())


def test_expired_reservation_never_issues_new_external_charge(world):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    cid, _ = charges.reserve(actor, aid, installment.id, uuid4())
    charges.clock = lambda: timezone.now() + timedelta(hours=1)
    charges.recover(cid)
    assert not gateway.calls and PaymentCharge.objects.get().status == "UNKNOWN"


def test_receiver_disabled_between_external_effect_and_finalize_hides_code(world):
    _, actor, aid, installment, config, gateway, charges = arrange(world)
    original = gateway.create_charge

    def disable(command):
        result = original(command)
        with transaction.atomic():
            Tenant.objects.select_for_update().get(id=config.tenant_id)
            Creditor.objects.filter(id=config.creditor_id).update(status="INACTIVE")
        return result

    gateway.create_charge = disable
    result = charges.create(actor, aid, installment.id, uuid4())
    assert (
        result["pix_copy_paste"] == ""
        and PaymentCharge.objects.get().failure_code == "INELIGIBLE_AFTER_EFFECT"
    )


@pytest.mark.parametrize("body", [None, "untyped", b"x" * 65537])
def test_unbounded_or_untyped_webhook_body_rejected_before_verifier(body):
    with pytest.raises(PaymentError, match="invalid_webhook_body"):
        DjangoPaymentInbox().receive_webhook(body, {}, uuid4(), None)


def test_internal_evidence_and_settlement_check_require_trusted_boundaries():
    with pytest.raises(PaymentError, match="invalid_payment_evidence"):
        DjangoPaymentInbox().receive({})
    with pytest.raises(PaymentError, match="settlement_check_requires_transaction"):
        settlement_pending(uuid4(), uuid4())


def test_reversal_without_correlation_remains_recoverable(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.reserve(actor, aid, installment.id, uuid4())
    event = replace(
        event_for(PaymentCharge.objects.get(), config),
        kind=EventKind.REVERSED,
        external_reference=str(uuid4()),
    )
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event)
    assert inbox.process(eid) == "PENDING"
    assert not PaymentTransaction.objects.exists()
