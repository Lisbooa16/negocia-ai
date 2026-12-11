from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from .exceptions import InvalidPolicyError
from .validation import identity, reference, text, utc


@dataclass(frozen=True, slots=True)
class NegotiationPolicy:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    portfolio_id: UUID | None
    external_reference: str = field(repr=False)
    name: str = field(repr=False)
    enabled: bool
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        for value in (self.id, self.tenant_id, self.creditor_id):
            identity(value)
        if self.portfolio_id is not None:
            identity(self.portfolio_id)
        utc(self.created_at)
        utc(self.updated_at)
        if type(self.enabled) is not bool or self.updated_at < self.created_at:
            raise InvalidPolicyError("Invalid policy state")
        object.__setattr__(self, "name", text(self.name, 255))
        object.__setattr__(self, "external_reference", reference(self.external_reference))

    @classmethod
    def create(
        cls,
        tenant_id: UUID,
        creditor_id: UUID,
        portfolio_id: UUID | None,
        external_reference: str,
        name: str,
    ) -> "NegotiationPolicy":
        now = datetime.now(UTC)
        return cls(
            uuid4(), tenant_id, creditor_id, portfolio_id, external_reference, name, True, now, now
        )
