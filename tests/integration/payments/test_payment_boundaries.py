from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.django.models import (
    PaymentCharge,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.consumer_access.conftest import SyntheticAuthority
from tests.integration.negotiation.test_sessions import context
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("other", ["customer", "tenant"])
def test_other_consumer_cannot_create_or_read_charge(world, other):
    _, actor, aid, installment, _, _, charges = arrange(world)
    response = charges.create(actor, aid, installment.id, uuid4())
    foreign = context(world[0], world[3]) if other == "customer" else context(world[1], world[4])
    with pytest.raises(PaymentError, match="not_found"):
        charges.create(foreign, aid, installment.id, uuid4())
    with pytest.raises(PaymentError, match="not_found"):
        charges.get(foreign, response["id"])


def test_revoked_credentials_prevent_replay_without_second_external_charge(world):
    _, actor, aid, installment, config, gateway, charges = arrange(world)
    key = uuid4()
    charges.create(actor, aid, installment.id, key)
    DjangoConsumerAccessStore(SyntheticAuthority()).revoke(
        config.tenant_id, actor.principal.verification_id, "verification"
    )
    with pytest.raises(ConsumerAccessError):
        charges.create(actor, aid, installment.id, key)
    assert len(gateway.calls) == 1


@pytest.mark.parametrize(
    "mode", ["wrong_account", "malformed", "unavailable", "timeout_before", "reject"]
)
def test_external_failure_never_exposes_pix_or_releases_reservation(world, mode):
    _, actor, aid, installment, _, _, charges = arrange(world, gateway_mode=mode)
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["status"] == "UNKNOWN" and response["pix_copy_paste"] == ""
    assert PaymentCharge.objects.get().blocking


def test_confirmed_provider_expiration_controls_display(world):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    original = gateway.create_charge
    now = timezone.now()

    def shorter(command):
        return replace(original(command), expires_at=now + timedelta(seconds=2))

    gateway.create_charge = shorter
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["pix_copy_paste"]
    charges.clock = lambda: now + timedelta(seconds=3)
    assert charges.get(actor, response["id"])["pix_copy_paste"] == ""


def test_worker_fencing_and_external_confirmation_before_finalize(world):
    _, actor, aid, installment, config, gateway, charges = arrange(world)
    original = gateway.create_charge

    def confirmed(command):
        response = original(command)
        inbox = DjangoPaymentInbox()
        inbox.process(inbox.receive(event_for(PaymentCharge.objects.get(), config)))
        return response

    gateway.create_charge = confirmed
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["status"] == "CONFIRMED" and response["pix_copy_paste"] == ""
    assert Agreement.objects.get().status == "SETTLED"


def test_new_worker_fences_old_finalization(world):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    original = gateway.create_charge

    def takeover(command):
        response = original(command)
        PaymentCharge.objects.filter(id=command.charge_id).update(
            lease_until=timezone.now() - timedelta(seconds=1)
        )
        charges.recover(command.charge_id)
        return response

    gateway.create_charge = takeover
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["status"] == "PENDING" and PaymentCharge.objects.get().attempts == 2
    assert len(gateway.calls) == 1


def test_completed_inbox_requires_reconciliation_even_in_sql(world):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event_for(PaymentCharge.objects.get(), config))
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentWebhookEvent.objects.filter(id=eid).update(
            status="DONE", processed_at=timezone.now()
        )
    assert PaymentWebhookEvent.objects.get(id=eid).status == "PENDING"


def test_charge_creation_missing_configuration_fails_without_reservation(world):
    _, actor, aid, installment, _config, gateway, charges = arrange(world)
    # A new unconfigured creditor is represented by an absent configuration lookup.
    from unittest.mock import patch

    with patch(
        "modules.payments.infrastructure.charges.FinancialConfiguration.objects.filter"
    ) as query:
        query.return_value.order_by.return_value.first.return_value = None
        with pytest.raises(PaymentError, match="payment_configuration_unavailable"):
            charges.reserve(actor, aid, installment.id, uuid4())
    assert not PaymentCharge.objects.exists() and not gateway.calls
