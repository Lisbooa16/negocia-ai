from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.negotiation.application.counteroffers import GenerateCounterCommand
from modules.negotiation.domain.counteroffers import CounterBudget
from modules.negotiation.domain.session import NegotiationError
from modules.negotiation.infrastructure.idempotency import counter_intent


@pytest.mark.parametrize(
    "keys,active,legacy,prior_version",
    [
        ([], "", "x" * 32, None),
        ({}, 1, "x" * 32, None),
        ({"bad.version": "x" * 32}, "bad.version", "", None),
        ({1: "x" * 32}, "", "", None),
        ({"v1": "x" * 32}, "v2", "", None),
        ({}, "v1", "x" * 32, None),
        ({"v1": "short"}, "v1", "", None),
        ({"v1": 3}, "v1", "", None),
        ({}, "", "", None),
        ({"v1": "x" * 32}, "v1", "", "missing"),
    ],
)
def test_invalid_or_missing_hmac_configuration_fails_closed(
    settings, keys, active, legacy, prior_version
):
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = keys
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = active
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY = legacy
    command = GenerateCounterCommand(
        uuid4(), 1, uuid4(), uuid4(), CounterBudget(Decimal("2"), Decimal("0"))
    )
    prior = SimpleNamespace(hmac_key_version=prior_version) if prior_version else None
    with pytest.raises(NegotiationError, match="idempotency_unavailable"):
        counter_intent(command, prior)


@pytest.mark.parametrize(
    "setting",
    ["SECRET_KEY", "CONSUMER_RATE_HMAC_KEY", "LOGIN_RATE_HMAC_KEY", "CUSTOMER_CPF_HMAC_KEY"],
)
def test_hmac_cannot_reuse_security_keys(settings, setting):
    secret = "synthetic-common-security-key-00001"
    setattr(settings, setting, secret)
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS = {"v1": secret}
    settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION = "v1"
    command = GenerateCounterCommand(
        uuid4(), 1, uuid4(), uuid4(), CounterBudget(Decimal("2"), Decimal("0"))
    )
    with pytest.raises(NegotiationError, match="idempotency_unavailable"):
        counter_intent(command, None)
