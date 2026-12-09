from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from .exceptions import InvalidFinancialError, InvalidPortfolioError
from .portfolio import reference


def technical_reference(value: str) -> str:
    try:
        return reference(value)
    except InvalidPortfolioError:
        raise InvalidFinancialError("Invalid technical reference") from None


def validate_identity(*values: UUID) -> None:
    if not all(isinstance(value, UUID) for value in values):
        raise InvalidFinancialError("UUID required")


def validate_timestamp(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise InvalidFinancialError("UTC aware timestamp required")


@dataclass(frozen=True, slots=True)
class Contract:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    customer_id: UUID
    external_reference: str = field(repr=False)
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        validate_identity(self.id, self.tenant_id, self.creditor_id, self.customer_id)
        validate_timestamp(self.created_at)
        validate_timestamp(self.updated_at)
        if self.updated_at < self.created_at:
            raise InvalidFinancialError("Invalid timestamp order")
        object.__setattr__(self, "external_reference", technical_reference(self.external_reference))

    @classmethod
    def create(
        cls, tenant_id: UUID, creditor_id: UUID, customer_id: UUID, external_reference: str
    ) -> "Contract":
        now = datetime.now(UTC)
        return cls(uuid4(), tenant_id, creditor_id, customer_id, external_reference, now, now)
