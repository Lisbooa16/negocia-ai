import base64
import binascii
import hashlib
import hmac
import re

from django.conf import settings
from django.db import connection, transaction
from django.views.decorators.debug import sensitive_variables

from modules.debts.domain.cpf import CPF
from modules.debts.domain.exceptions import CustomerKeyUnavailableError
from modules.debts.infrastructure.django.models import Customer, CustomerCPFKey
from modules.debts.infrastructure.security.cpf_hmac import cpf_hmac
from modules.tenancy.application.tenant_context import TenantContext, require_context


@sensitive_variables()
def configured_key() -> tuple[bytes, str]:
    raw = getattr(settings, "CUSTOMER_CPF_HMAC_KEY", "")
    version = getattr(settings, "CUSTOMER_CPF_HMAC_KEY_VERSION", "")
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError, binascii.Error):
        raise CustomerKeyUnavailableError("Customer identity configuration unavailable") from None
    if (
        len(key) < 32
        or not isinstance(version, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", version)
    ):
        raise CustomerKeyUnavailableError("Customer identity configuration unavailable")
    return key, version


@sensitive_variables()
def verifier(key: bytes, version: str) -> str:
    return hmac.new(
        key,
        b"negocia-ai:customer-cpf-key-verifier:v1\x00" + version.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


@sensitive_variables()
def verify_key() -> tuple[bytes, str]:
    key, version = configured_key()
    current = CustomerCPFKey.objects.filter(pk=1).first()
    if (
        current is None
        or current.version != version
        or not hmac.compare_digest(current.verifier, verifier(key, version))
    ):
        raise CustomerKeyUnavailableError("Customer identity configuration unavailable")
    return key, version


@sensitive_variables()
def initialize_key() -> None:
    key, version = configured_key()
    with transaction.atomic():
        # A transaction-scoped PostgreSQL advisory lock serializes singleton creation
        # even when the row does not yet exist. No customer operation initializes it.
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(210021)")
        current = CustomerCPFKey.objects.select_for_update().filter(pk=1).first()
        if current is None:
            if Customer.objects.exists():
                raise CustomerKeyUnavailableError("Existing identities require controlled recovery")
            CustomerCPFKey.objects.create(pk=1, version=version, verifier=verifier(key, version))
        verify_key()


class HMACCPFFingerprinter:
    def fingerprint(self, context: TenantContext, cpf: CPF) -> tuple[str, str]:
        require_context(context)
        cpf.__post_init__()
        key, version = verify_key()
        return cpf_hmac(key, version, context.tenant_id, cpf), version
