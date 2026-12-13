from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from modules.negotiation.infrastructure.django.models import NegotiationCommand
from tests.integration.negotiation.test_ordered_races import setup

pytestmark = pytest.mark.django_db(transaction=True)


def test_populated_legacy_command_upgrade_reverse_reapply_preserves_replay(world, settings):
    _, actor, _, _, repo, command, _ = setup(world, settings)
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = {}
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = ""
    first = repo.counter(actor, command)
    before = list(NegotiationCommand.objects.order_by("id").values())
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    baseline = [("negotiation", "0013_negotiationsession_neg_session_offer_projection")]
    try:
        for _ in range(2):
            MigrationExecutor(connection).migrate(baseline)
            MigrationExecutor(connection).migrate(leaves)
            assert list(NegotiationCommand.objects.order_by("id").values()) == before
            assert repo.counter(actor, command) == {**first, "replayed": True}
    finally:
        MigrationExecutor(connection).migrate(leaves)


@pytest.mark.parametrize(
    "version,operation", [("", "COUNTER"), ("bad.version", "COUNTER"), ("v1", "INITIAL")]
)
def test_hmac_version_constraint_rejects_invalid_sql_rows(world, settings, version, operation):
    setup(world, settings)
    original = NegotiationCommand.objects.get(operation="INITIAL")
    with pytest.raises(IntegrityError) as failure, transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO negotiation_negotiationcommand (id, tenant_id, customer_id, debt_id, session_id, operation, key, intent, created_at, revision_id, hmac_key_version) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [
                    uuid4(),
                    original.tenant_id,
                    original.customer_id,
                    original.debt_id,
                    original.session_id,
                    operation,
                    uuid4(),
                    original.intent,
                    original.created_at,
                    original.revision_id,
                    version,
                ],
            )
    assert failure.value.__cause__.diag.constraint_name == "neg_command_hmac_version"


def test_hmac_version_is_append_only(world, settings):
    setup(world, settings)
    original = NegotiationCommand.objects.get(operation="INITIAL")
    with pytest.raises(IntegrityError) as failure, transaction.atomic():
        NegotiationCommand.objects.filter(id=original.id).update(hmac_key_version="v1")
    assert failure.value.__cause__.diag.constraint_name == "neg_append_only"
