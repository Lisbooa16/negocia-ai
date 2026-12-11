from uuid import uuid4

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.negotiation.application.sessions import StartNegotiation
from modules.negotiation.infrastructure.django.models import NegotiationEvent, NegotiationSession
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_session_upgrade_reverse_reapply(world):
    assert connection.vendor == "postgresql"
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    actor = context(tenant, customer)
    session = StartNegotiation(DjangoSessionRepository()).execute(actor, row.id, uuid4()).session
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    before = list(NegotiationSession.objects.values())
    events = list(NegotiationEvent.objects.values())
    baseline = [("negotiation", "0001_initial")]
    try:
        for _ in range(2):
            MigrationExecutor(connection).migrate(baseline)
            historical = (
                MigrationExecutor(connection)
                .loader.project_state(baseline)
                .apps.get_model("negotiation", "NegotiationSession")
            )
            assert historical.objects.get(id=session.id).status == "OPEN"
            MigrationExecutor(connection).migrate(leaves)
            assert list(NegotiationSession.objects.values()) == before
            assert list(NegotiationEvent.objects.values()) == events
    finally:
        MigrationExecutor(connection).migrate(leaves)
