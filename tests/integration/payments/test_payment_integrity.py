from dataclasses import replace
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction

from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentCommand,
    PaymentEvent,
    PaymentOutbox,
    PaymentReconciliation,
    PaymentTransaction,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "model",
    [
        PaymentTransaction,
        PaymentAllocation,
        PaymentReconciliation,
        PaymentEvent,
        PaymentOutbox,
        PaymentCommand,
    ],
)
@pytest.mark.parametrize("operation", ["update", "delete"])
def test_financial_evidence_append_only_sql(world, model, operation):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert model.objects.exists()
    with pytest.raises(IntegrityError), transaction.atomic():
        rows = model.objects.all()
        if operation == "delete":
            rows.delete()
        else:
            from django.db.models import F

            rows.update(tenant_id=F("tenant_id"))


@pytest.mark.parametrize(
    "change", ["tenant_id", "amount", "account", "provider_key", "installment_id"]
)
def test_charge_identity_cannot_be_changed(world, change):
    _, actor, aid, installment, _, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    value = (
        "1.00"
        if change == "amount"
        else "different"
        if change in {"account", "provider_key"}
        else uuid4()
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentCharge.objects.update(**{change: value})


def test_paid_projection_requires_matching_allocation_at_commit(world):
    _, actor, aid, installment, _, _, charges = arrange(world)
    charges.reserve(actor, aid, installment.id, uuid4())
    state = InstallmentPaymentState.objects.get()
    from django.utils import timezone

    with pytest.raises(IntegrityError), transaction.atomic():
        InstallmentPaymentState.objects.filter(id=state.id).update(
            status="PAID", version=2, allocation_id=uuid4(), paid_at=timezone.now()
        )
    assert InstallmentPaymentState.objects.get().status == "PENDING"


def test_second_charge_rejected_by_unique_index_even_with_direct_insert(world):
    _, actor, aid, installment, _, _, charges = arrange(world)
    charges.reserve(actor, aid, installment.id, uuid4())
    row = PaymentCharge.objects.get()
    row.id, row.external_reference, row.provider_key = uuid4(), str(uuid4()), str(uuid4())
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save(force_insert=True)


def test_webhook_normalized_identity_is_immutable(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    event = event_for(PaymentCharge.objects.get(), config)
    eid = inbox.receive(event)
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentWebhookEvent.objects.filter(id=eid).update(normalized={})


def test_suspended_tenant_preserves_financial_fact_without_allocation(world):
    from modules.tenancy.infrastructure.django.models import Tenant

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    Tenant.objects.filter(id=config.tenant_id).update(status="SUSPENDED")
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
    assert PaymentTransaction.objects.count() == 1 and not PaymentAllocation.objects.exists()
    assert PaymentReconciliation.objects.get().reason == "TENANT_SUSPENDED"


def test_wrong_account_rejected_before_durable_receive(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    with pytest.raises(PaymentError, match="webhook_account_mismatch"):
        DjangoPaymentInbox().receive(
            replace(event_for(PaymentCharge.objects.get(), config), account="other")
        )
    assert not PaymentWebhookEvent.objects.exists()


def test_gate_blocks_new_negotiation_without_changing_active_lookup(world):
    from modules.agreements.infrastructure.lookup import DjangoActiveAgreementLookup
    from modules.negotiation.application.eligibility import AgreementState
    from modules.negotiation.domain.session import NegotiationError
    from modules.negotiation.infrastructure.sessions import DjangoSessionRepository

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    inbox = DjangoPaymentInbox()
    inbox.process(inbox.receive(event_for(charge, config)))
    with transaction.atomic():
        assert (
            DjangoActiveAgreementLookup().lookup(charge.tenant_id, charge.debt_id)
            is AgreementState.NONE
        )
    with pytest.raises(NegotiationError, match="financial_settlement_pending"):
        DjangoSessionRepository().start(actor, charge.debt_id, uuid4())


@pytest.mark.parametrize("field", ["customer_id", "installment_id"])
def test_command_cannot_point_to_another_consumer_or_obligation_even_in_sql(world, field):
    _, actor, aid, installment, _, _, charges = arrange(world)
    charges.reserve(actor, aid, installment.id, uuid4())
    command = PaymentCommand.objects.get()
    command.id, command.key = uuid4(), uuid4()
    setattr(command, field, uuid4())
    with pytest.raises(IntegrityError), transaction.atomic():
        command.save(force_insert=True)
    assert PaymentCommand.objects.count() == 1
