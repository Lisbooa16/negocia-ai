from dataclasses import replace
from hashlib import sha256
from hmac import new as hmac_new
from uuid import uuid4

import pytest

from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.django.models import NegotiationCommand, OfferRevision
from tests.integration.negotiation.test_ordered_races import setup

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("no_solution", [False, True])
def test_rotation_preserves_replay_and_uses_active_version_for_new_commands(
    world, settings, legacy, no_solution
):
    _, actor, _, _, repo, command, _ = setup(world, settings)
    original_key = settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = {} if legacy else {"v1": original_key}
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = "" if legacy else "v1"
    if no_solution:
        from decimal import Decimal

        command = replace(command, budget=replace(command.budget, monthly=Decimal("0.01")))
    first = repo.counter(actor, command)
    record = NegotiationCommand.objects.get(operation="COUNTER")
    assert record.hmac_key_version == (None if legacy else "v1")
    canonical = f"{command.session_id}:{command.expected_session_version}:{command.expected_offer_revision}:{command.budget.monthly:.2f}:{command.budget.down_payment:.2f}:{command.first_payment_date}"
    if not legacy:
        canonical = f"negocia-ai:counter:v1:{canonical}"
    assert record.intent == hmac_new(original_key.encode(), canonical.encode(), sha256).hexdigest()
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = {
        "v1": original_key,
        "v2": "synthetic-rotated-key-independent-000002",
    }
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = "v2"
    assert repo.counter(actor, command) == {**first, "replayed": True}
    next_command = replace(
        command,
        key=uuid4(),
        expected_session_version=first.get("session_version", command.expected_session_version),
        expected_offer_revision=command.expected_offer_revision
        if no_solution
        else OfferRevision.objects.get(id=first["id"]).id,
    )
    repo.counter(actor, next_command)
    assert NegotiationCommand.objects.get(key=next_command.key).hmac_key_version == "v2"
    revisions = OfferRevision.objects.count()
    if legacy:
        settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = ""
    else:
        settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = {
            "v2": settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS["v2"]
        }
    with pytest.raises(NegotiationError, match="idempotency_unavailable"):
        repo.counter(actor, command)
    assert OfferRevision.objects.count() == revisions
    assert "budget" not in {f.name for f in NegotiationCommand._meta.fields}
