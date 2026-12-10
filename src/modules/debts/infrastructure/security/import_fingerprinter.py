import hashlib
import hmac
from uuid import UUID

from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import verify_key
from modules.tenancy.application.tenant_context import TenantContext, require_context


def fingerprint(context: TenantContext, portfolio_id: UUID, content: bytes) -> tuple[str, str]:
    require_context(context)
    key, version = verify_key()
    message = (
        b"negocia-ai:portfolio-csv:v1\x00"
        + version.encode("ascii")
        + b"\x00"
        + context.tenant_id.bytes
        + portfolio_id.bytes
        + content
    )
    return hmac.new(key, message, hashlib.sha256).hexdigest(), version
