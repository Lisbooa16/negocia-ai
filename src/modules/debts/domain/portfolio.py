import unicodedata
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

from modules.tenancy.domain.entities import normalize_reference
from modules.tenancy.domain.exceptions import InvalidAttributesError

from .exceptions import InvalidPortfolioError


class PortfolioStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


def normalize_name(value: str) -> str:
    if not isinstance(value, str) or any(
        unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value
    ):
        raise InvalidPortfolioError("Invalid portfolio name")
    result = value.strip()
    if not result or len(result) > 255:
        raise InvalidPortfolioError("Invalid portfolio name")
    return result


def reference(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or any(unicodedata.category(char) == "Cc" for char in value)
    ):
        raise InvalidPortfolioError("Invalid portfolio reference")
    try:
        return normalize_reference(value)
    except InvalidAttributesError:
        raise InvalidPortfolioError("Invalid portfolio reference") from None


def portfolio_status(value: PortfolioStatus) -> PortfolioStatus:
    try:
        return PortfolioStatus(value)
    except (TypeError, ValueError):
        raise InvalidPortfolioError("Invalid portfolio status") from None


@dataclass(frozen=True, slots=True)
class Portfolio:
    id: UUID
    tenant_id: UUID
    creditor_id: UUID
    external_reference: str = field(repr=False)
    name: str = field(repr=False)
    status: PortfolioStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not all(
            isinstance(value, UUID) for value in (self.id, self.tenant_id, self.creditor_id)
        ):
            raise InvalidPortfolioError("UUID required")
        for value in (self.created_at, self.updated_at):
            if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
                raise InvalidPortfolioError("UTC aware timestamp required")
        if self.updated_at < self.created_at:
            raise InvalidPortfolioError("Invalid timestamp order")
        object.__setattr__(self, "name", normalize_name(self.name))
        object.__setattr__(self, "external_reference", reference(self.external_reference))
        object.__setattr__(self, "status", portfolio_status(self.status))

    @classmethod
    def create(
        cls, tenant_id: UUID, creditor_id: UUID, external_reference: str, name: str
    ) -> "Portfolio":
        now = datetime.now(UTC)
        return cls(
            uuid4(),
            tenant_id,
            creditor_id,
            external_reference,
            name,
            PortfolioStatus.ACTIVE,
            now,
            now,
        )

    def update(
        self, *, name: str | None = None, status: PortfolioStatus | None = None
    ) -> "Portfolio":
        candidate = replace(
            self,
            name=self.name if name is None else name,
            status=self.status if status is None else status,
        )
        return (
            self
            if candidate == self
            else replace(candidate, updated_at=max(datetime.now(UTC), self.updated_at))
        )
