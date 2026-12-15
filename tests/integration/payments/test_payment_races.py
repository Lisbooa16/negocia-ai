from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import connection, connections

from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.django.models import (
    PaymentAllocation,
    PaymentCharge,
    PaymentTransaction,
)
from modules.payments.infrastructure.reconciliation import DjangoPaymentInbox
from tests.integration.consumer_access.test_concurrency import wait_for_lock
from tests.integration.payments.test_flow import arrange, event_for

pytestmark = pytest.mark.django_db(transaction=True)


def racing_commit(first, second):
    """Observe independent connection waiting on the first operation's real commit."""
    ready, pids = Event(), []
    database = connections["default"]
    original = database.commit
    future = None

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pids.append(cursor.fetchone()[0])
            ready.set()
            try:
                return second()
            except PaymentError as error:
                return error.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(1) as pool:

        def commit():
            nonlocal future
            if future is None:
                future = pool.submit(worker)
                assert ready.wait(10)
                wait_for_lock(pids[0])
            original()

        with patch.object(database, "commit", commit):
            result = first()
        assert future is not None
        return result, future.result(20)


@pytest.mark.parametrize("same_key", [True, False])
def test_charge_reservations_serialize(world, same_key):
    _, actor, aid, installment, _, _, charges = arrange(world)
    key = uuid4()
    first, second = racing_commit(
        lambda: charges.reserve(actor, aid, installment.id, key),
        lambda: charges.reserve(actor, aid, installment.id, key if same_key else uuid4()),
    )
    assert first[1] is False
    assert second == (first[0], True) if same_key else second == "charge_already_reserved"
    assert PaymentCharge.objects.count() == 1


@pytest.mark.parametrize(
    "same_event,same_transaction", [(True, True), (False, True), (False, False)]
)
def test_concurrent_confirmations_deduplicate_three_levels(world, same_event, same_transaction):
    from dataclasses import replace

    _, actor, aid, installment, config, _, charges = arrange(world)
    charges.create(actor, aid, installment.id, uuid4())
    event = event_for(PaymentCharge.objects.get(), config)
    inbox = DjangoPaymentInbox()
    first_id = inbox.receive(event)
    second_id = (
        first_id
        if same_event
        else inbox.receive(
            replace(
                event,
                external_event_id=str(uuid4()),
                external_transaction_id=event.external_transaction_id
                if same_transaction
                else str(uuid4()),
            )
        )
    )
    first, second = racing_commit(lambda: inbox.process(first_id), lambda: inbox.process(second_id))
    assert first == second == "DONE"
    assert PaymentAllocation.objects.count() == 1
    assert PaymentTransaction.objects.count() == (1 if same_transaction else 2)
