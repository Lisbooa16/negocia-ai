import base64
import binascii
import re

from django.core.exceptions import ImproperlyConfigured


def validate_customer_key(raw, version):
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
    if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", version):
        raise ImproperlyConfigured(
            "CUSTOMER_CPF_HMAC_KEY_VERSION must be an explicit ASCII version (1-32 characters)."
        )
