import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from .exceptions import InvalidCustomerError


def normalize_name(value: str) -> str:
    if not isinstance(value, str) or any(
        unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value
    ):
        raise InvalidCustomerError("Invalid customer name")
    result = value.strip()
    if not result or len(result) > 255:
        raise InvalidCustomerError("Invalid customer name")
    return result


@dataclass(frozen=True, slots=True)
class Customer:
    id: UUID
    tenant_id: UUID
    full_name: str = field(repr=False)
    cpf_fingerprint: str = field(repr=False)
    cpf_key_version: str = field(repr=False)
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not all(isinstance(value, UUID) for value in (self.id, self.tenant_id)):
            raise InvalidCustomerError("UUID required")
        for value in (self.created_at, self.updated_at):
            if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
                raise InvalidCustomerError("UTC aware timestamp required")
        if self.updated_at < self.created_at:
            raise InvalidCustomerError("Invalid timestamp order")
        object.__setattr__(self, "full_name", normalize_name(self.full_name))
        if not isinstance(self.cpf_fingerprint, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.cpf_fingerprint
        ):
            raise InvalidCustomerError("Invalid identity fingerprint")
        if not isinstance(self.cpf_key_version, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,32}", self.cpf_key_version
        ):
            raise InvalidCustomerError("Invalid identity version")

    @classmethod
    def create(cls, tenant_id: UUID, full_name: str, fingerprint: str, version: str) -> "Customer":
        now = datetime.now(UTC)
        return cls(uuid4(), tenant_id, full_name, fingerprint, version, now, now)

    def rename(self, full_name: str) -> "Customer":
        name = normalize_name(full_name)
        if name == self.full_name:
            return self
        return replace(self, full_name=name, updated_at=datetime.now(UTC))
