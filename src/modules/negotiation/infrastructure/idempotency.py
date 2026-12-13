"""Versioned counter-command fingerprints; budgets exist only in request memory."""

import re
from hmac import new as hmac_new

from django.conf import settings

from modules.negotiation.domain.session import NegotiationError


def counter_intent(command, prior):
    keys = settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEYS
    active = settings.NEGOTIATION_IDEMPOTENCY_HMAC_ACTIVE_VERSION
    legacy = settings.NEGOTIATION_IDEMPOTENCY_HMAC_KEY
    if not isinstance(keys, dict) or not isinstance(active, str):
        raise NegotiationError("idempotency_unavailable", 503)
    if any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", v) for v in keys):
        raise NegotiationError("idempotency_unavailable", 503)
    if (keys or active) and active not in keys:
        raise NegotiationError("idempotency_unavailable", 503)
    version = prior.hmac_key_version if prior else active or None
    secret = keys.get(version) if version is not None else legacy
    if (
        not isinstance(secret, str)
        or len(secret) < 32
        or secret
        in (
            settings.SECRET_KEY,
            settings.CONSUMER_RATE_HMAC_KEY,
            settings.LOGIN_RATE_HMAC_KEY,
            settings.CUSTOMER_CPF_HMAC_KEY,
        )
    ):
        raise NegotiationError("idempotency_unavailable", 503)
    canonical = f"{command.session_id}:{command.expected_session_version}:{command.expected_offer_revision}:{command.budget.monthly:.2f}:{command.budget.down_payment:.2f}:{command.first_payment_date}"
    if version is not None:
        canonical = f"negocia-ai:counter:{version}:{canonical}"
    return hmac_new(secret.encode(), canonical.encode(), "sha256").hexdigest(), version
