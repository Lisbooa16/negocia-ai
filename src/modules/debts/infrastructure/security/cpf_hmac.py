"""Canonical CPF strategy, independent of settings and persistence."""

import hashlib
import hmac
from uuid import UUID

from modules.debts.domain.cpf import CPF


def cpf_hmac(key: bytes, version: str, tenant_id: UUID, cpf: CPF) -> str:
    message = (
        b"negocia-ai:customer-cpf:v1\x00"
        + version.encode("ascii")
        + b"\x00"
        + tenant_id.bytes
        + cpf.digits.encode("ascii")
    )
    return hmac.new(key, message, hashlib.sha256).hexdigest()
