import hashlib
import hmac
from uuid import UUID

from modules.debts.domain.cpf import CPF
from modules.debts.infrastructure.security.cpf_hmac import cpf_hmac


def test_hmac_separates_tenants_keys_versions_and_domains():
    key, other_key = bytes(range(32)), bytes(range(1, 33))
    tenant, other_tenant = UUID(int=1), UUID(int=2)
    cpf = CPF.from_value("00000000191")
    result = cpf_hmac(key, "v1", tenant, cpf)
    expected = hmac.new(
        key, b"negocia-ai:customer-cpf:v1\x00v1\x00" + tenant.bytes + b"00000000191", hashlib.sha256
    ).hexdigest()
    assert result == expected and len(result) == 64
    assert cpf_hmac(key, "v1", tenant, CPF.from_value("000.000.001-91")) == result
    assert cpf_hmac(key, "v1", other_tenant, cpf) != result
    assert cpf_hmac(other_key, "v1", tenant, cpf) != result
    assert cpf_hmac(key, "v2", tenant, cpf) != result
    assert (
        hmac.new(key, b"negocia-ai:customer-cpf-key-verifier:v1\x00v1", hashlib.sha256).hexdigest()
        != result
    )
