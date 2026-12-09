import base64
import binascii
import hmac
import re

from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables


@sensitive_variables()
def validate_customer_key(raw, version, *, other_secrets=()):
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise ImproperlyConfigured(
            "CUSTOMER_CPF_HMAC_KEY must encode at least 32 random bytes in Base64."
        ) from None
    if len(key) < 32:
        raise ImproperlyConfigured(
            "CUSTOMER_CPF_HMAC_KEY must encode at least 32 random bytes in Base64."
        )
    # Configuration guardrails, not an estimate or proof of entropy. This public
    # fixture is deliberately accepted only by test settings, never production.
    if key == bytes(range(32)) or len(set(key)) == 1:
        raise ImproperlyConfigured("CUSTOMER_CPF_HMAC_KEY must be an independent random key.")
    for secret in other_secrets:
        if not secret:
            continue
        # Catch reuse of both literal secret text and Base64-encoded key material.
        candidates = [secret.encode("utf-8")]
        try:
            candidates.append(base64.b64decode(secret, validate=True))
        except (ValueError, binascii.Error):
            pass
        if any(hmac.compare_digest(key, candidate) for candidate in candidates):
            raise ImproperlyConfigured("CUSTOMER_CPF_HMAC_KEY must be an independent random key.")
    if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", version):
        raise ImproperlyConfigured(
            "CUSTOMER_CPF_HMAC_KEY_VERSION must be an explicit ASCII version (1-32 characters)."
        )
