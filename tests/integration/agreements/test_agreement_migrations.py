from uuid import uuid4

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from modules.negotiation.application.offers import GenerateInitialCommand
from modules.negotiation.infrastructure.django.models import (
    NegotiationSession,
    OfferOption,
    OfferRevision,
)
from modules.negotiation.infrastructure.offers import DjangoOfferRepository
from modules.negotiation.infrastructure.sessions import DjangoSessionRepository
from tests.integration.consumer_access.conftest import debt
from tests.integration.negotiation.test_eligibility import published_policy
from tests.integration.negotiation.test_sessions import context

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_neg6_upgrade_reverse_reapply(world):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    published_policy(row)
    actor = context(tenant, customer)
    session = DjangoSessionRepository().start(actor, row.id, uuid4()).session
    DjangoOfferRepository().initial(actor, GenerateInitialCommand(session.id, 1, uuid4()))
    models = (NegotiationSession, OfferRevision, OfferOption)
    before = [list(model.objects.order_by("pk").values()) for model in models]
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    baseline = [
        ("agreements", None),
        ("negotiation", "0015_negotiationcommand_neg_command_hmac_version"),
        ("audit", "0020_remove_auditevent_audit_valid_result_and_more"),
    ]
    try:
        for _ in range(2):
            MigrationExecutor(connection).migrate(baseline)
            assert [list(model.objects.order_by("pk").values()) for model in models] == before
            MigrationExecutor(connection).migrate(leaves)
            assert [list(model.objects.order_by("pk").values()) for model in models] == before
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT convalidated,condeferrable FROM pg_constraint WHERE conname='agr_option_fk'"
                )
                assert cursor.fetchone() == (True, False)
                cursor.execute(
                    "SELECT indexdef FROM pg_indexes WHERE indexname='agr_one_blocking_debt'"
                )
                definition = cursor.fetchone()[0]
                assert "UNIQUE" in definition and "WHERE" in definition
    finally:
        MigrationExecutor(connection).migrate(leaves)
