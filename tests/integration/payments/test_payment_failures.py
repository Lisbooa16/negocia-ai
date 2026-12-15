from dataclasses import replace
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement
from modules.audit.domain.exceptions import AuditUnavailableError
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import DjangoCharges
from modules.payments.infrastructure.django.models import (
    OutboxDelivery,
    PaymentCharge,
    PaymentQueryRecovery,
    PaymentWebhookEvent,
)
from modules.payments.infrastructure.outbox import DjangoPaymentOutbox
from modules.payments.infrastructure.overdue import DjangoOverdue, OverdueAuthority, consolidated
from modules.payments.infrastructure.reconciliation import (
    DjangoPaymentInbox,
    PersistedPaymentAuthority,
)
from tests.integration.payments.test_flow import arrange, event_for
from tests.integration.payments.test_payment_overdue import initialize_states

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "error", [TimeoutError, ConnectionError, TypeError, ValueError, AttributeError]
)
def test_transport_and_malformed_results_are_sanitized_and_reserved(world, error):
    _, actor, aid, installment, _, gateway, charges = arrange(world)

    def fail(command):
        raise error("sensitive provider detail must not escape")

    gateway.create_charge = fail
    response = charges.create(actor, aid, installment.id, uuid4())
    assert response["status"] == "UNKNOWN" and not response["pix_copy_paste"]
    charge = PaymentCharge.objects.get()
    assert charge.failure_code in {"AMBIGUOUS", "INVALID_RESPONSE"}


@pytest.mark.parametrize("guard", ["lease", "future", "exhausted"])
def test_recovery_work_guards_avoid_external_effects(world, guard):
    _, actor, aid, installment, _, gateway, charges = arrange(world)
    cid, _ = charges.reserve(actor, aid, installment.id, uuid4())
    updates = (
        {"lease_until": timezone.now() + timedelta(minutes=1)}
        if guard == "lease"
        else (
            {"next_attempt_at": timezone.now() + timedelta(hours=1)}
            if guard == "future"
            else {"attempts": 8}
        )
    )
    PaymentCharge.objects.filter(id=cid).update(**updates)
    charges.recover(cid)
    assert not gateway.calls and PaymentCharge.objects.get().status == "CREATING"
    PaymentQueryRecovery.objects.create(
        tenant_id=PaymentCharge.objects.get().tenant_id,
        charge_id=cid,
        **({"next_attempt_at": timezone.now()} | updates),
    )
    assert DjangoPaymentInbox().query(cid, gateway) == "DEFERRED"


@pytest.mark.parametrize("fault", ["oversize", "list", "scope"])
def test_query_rejects_invalid_batch_and_scope_without_financial_mutation(world, fault):
    _, actor, aid, installment, config, gateway, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    charge = PaymentCharge.objects.get()
    event = event_for(charge, config)
    gateway.events = (
        (event,) * 101
        if fault == "oversize"
        else []
        if fault == "list"
        else (replace(event, configuration_id=uuid4()),)
    )
    PaymentCharge.objects.filter(id=charge.id).update(next_attempt_at=timezone.now())
    assert DjangoPaymentInbox().query(charge.id, gateway) == "INVALID_QUERY"
    assert not PaymentWebhookEvent.objects.exists()


def test_policy_unavailable_blocks_emission_and_scheduler_batch_reports_it(world):
    _, actor, aid, installment, _, gateway, _ = arrange(world)
    with pytest.raises(PaymentError, match="charge_policy_unavailable"):
        DjangoCharges(gateway).create(actor, aid, installment.id, uuid4())
    assert not PaymentCharge.objects.exists()
    initialize_states(actor, aid)
    future = timezone.now() + timedelta(days=60)
    assert DjangoOverdue(lambda: future).batch()["counts"] == {"tolerance_policy_unavailable": 1}


@pytest.mark.parametrize("limit", [0, -1, 1001, True])
def test_internal_batch_limits_rejected(limit):
    with pytest.raises(PaymentError, match="invalid_batch_limit"):
        DjangoOverdue().batch(limit)
    with pytest.raises(PaymentError, match="invalid_batch_limit"):
        DjangoPaymentOutbox().prepare("PAYMENTS", limit)


def test_authorities_cannot_fabricate_financial_evidence(world):
    _, _, aid, _, config, _, _ = arrange(world)
    with pytest.raises(PaymentError, match="payment_evidence_unavailable"):
        PersistedPaymentAuthority(uuid4()).authorize(config.tenant_id, aid)
    with pytest.raises(PaymentError, match="overdue_evidence_unavailable"):
        OverdueAuthority(uuid4()).authorize(config.tenant_id, aid)
    with pytest.raises(PaymentError, match="payment_projection_unavailable"):
        consolidated(Agreement.objects.get(id=aid), timezone.now())


def test_outbox_fails_after_finite_attempts_and_cursor_is_stable(world):
    arrange(world)
    dispatcher = DjangoPaymentOutbox()
    cursor = dispatcher.prepare("AGREEMENTS", 1)
    assert dispatcher.prepare("AGREEMENTS", 1, cursor) is None
    delivery = OutboxDelivery.objects.get()
    OutboxDelivery.objects.filter(id=delivery.id).update(attempts=7)
    assert dispatcher.deliver(delivery.id) == "FAILED"
    assert dispatcher.deliver(delivery.id) == "FAILED"
    assert OutboxDelivery.objects.get().attempts == 8
    with pytest.raises(PaymentError, match="invalid_outbox_origin"):
        dispatcher.prepare("INVALID")


def test_worker_command_records_failed_inbox_attempt_after_rollback(world, monkeypatch):
    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    inbox = DjangoPaymentInbox()
    eid = inbox.receive(event_for(PaymentCharge.objects.get(), config))

    def fail(*args, **kwargs):
        raise AuditUnavailableError()

    monkeypatch.setattr("modules.payments.infrastructure.reconciliation.audit", fail)
    out = StringIO()
    call_command("recover_payments", "inbox", stdout=out)
    row = PaymentWebhookEvent.objects.get(id=eid)
    assert (
        row.attempts == 1
        and row.status == "PENDING"
        and row.failure_code == "PROCESSING_UNAVAILABLE"
    )
    assert '"failed": 1' in out.getvalue()


def test_recovery_commands_process_reserved_charge_and_query_without_provider(world):
    _, actor, aid, installment, _, _, charges = arrange(world)
    cid, _ = charges.reserve(actor, aid, installment.id, uuid4())
    call_command("recover_payments", "charges", stdout=StringIO())
    assert PaymentCharge.objects.get().status == "UNKNOWN"
    PaymentCharge.objects.filter(id=cid).update(next_attempt_at=timezone.now())
    call_command("recover_payments", "transactions", stdout=StringIO())
    assert PaymentCharge.objects.get().attempts == 1
    assert PaymentQueryRecovery.objects.get().attempts == 1
    with pytest.raises(CommandError):
        call_command("recover_payments", "charges", limit=0, stdout=StringIO())
