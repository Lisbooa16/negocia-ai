import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from .enums import CreditorStatus, TenantStatus
from .exceptions import InvalidAttributesError, TenantSuspendedError


def required(value: str, field: str, limit: int = 255) -> str:
    value = value.strip()
    if not value or len(value) > limit:
        raise InvalidAttributesError(f"{field} must contain 1 to {limit} characters")
    return value


def normalize_slug(value: str) -> str:
    value = required(value, "slug", 100).lower()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        raise InvalidAttributesError("Invalid slug; use ASCII letters, digits and single hyphens")
    return value


def normalize_reference(value: str) -> str:
    value = required(value.casefold(), "external_reference", 100)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value):
        raise InvalidAttributesError("Invalid external_reference")
    return value


def validate_times(created_at: datetime, updated_at: datetime) -> None:
    if any(
        (offset := value.utcoffset()) is None or offset.total_seconds() != 0
        for value in (created_at, updated_at)
    ):
        raise InvalidAttributesError("Timestamps must be timezone-aware UTC")


@dataclass(frozen=True, slots=True)
class Tenant:
    id: UUID
    name: str
    slug: str
    status: TenantStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", required(self.name, "name"))
        object.__setattr__(self, "slug", normalize_slug(self.slug))
        try:
            object.__setattr__(self, "status", TenantStatus(self.status))
        except ValueError as exc:
            raise InvalidAttributesError("Invalid tenant status") from exc
        validate_times(self.created_at, self.updated_at)

    @classmethod
    def create(cls, name: str, slug: str) -> "Tenant":
        now = datetime.now(UTC)
        return cls(uuid4(), name, slug, TenantStatus.ACTIVE, now, now)

    def ensure_active(self) -> None:
        if self.status != TenantStatus.ACTIVE:
            raise TenantSuspendedError("Tenant is suspended")

    def change_status(self, status: TenantStatus) -> "Tenant":
        try:
            status = TenantStatus(status)
        except ValueError as exc:
            raise InvalidAttributesError("Invalid tenant status") from exc
        return (
            self
            if status == self.status
            else replace(self, status=status, updated_at=datetime.now(UTC))
        )


@dataclass(frozen=True, slots=True)
class Creditor:
    id: UUID
    tenant_id: UUID
    external_reference: str
    legal_name: str
    display_name: str
    status: CreditorStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, UUID):
            raise InvalidAttributesError("tenant_id must be a UUID")
        object.__setattr__(self, "external_reference", normalize_reference(self.external_reference))
        object.__setattr__(self, "legal_name", required(self.legal_name, "legal_name"))
        if len(self.display_name.strip()) > 255:
            raise InvalidAttributesError("display_name exceeds 255 characters")
        object.__setattr__(self, "display_name", self.display_name.strip())
        try:
            object.__setattr__(self, "status", CreditorStatus(self.status))
        except ValueError as exc:
            raise InvalidAttributesError("Invalid creditor status") from exc
        validate_times(self.created_at, self.updated_at)

    @classmethod
    def create(
        cls, tenant_id: UUID, external_reference: str, legal_name: str, display_name: str = ""
    ) -> "Creditor":
        now = datetime.now(UTC)
        return cls(
            uuid4(),
            tenant_id,
            external_reference,
            legal_name,
            display_name,
            CreditorStatus.ACTIVE,
            now,
            now,
        )

    def change_status(self, status: CreditorStatus) -> "Creditor":
        try:
            status = CreditorStatus(status)
        except ValueError as exc:
            raise InvalidAttributesError("Invalid creditor status") from exc
        return (
            self
            if status == self.status
            else replace(self, status=status, updated_at=datetime.now(UTC))
        )

    def update(
        self,
        *,
        legal_name: str | None = None,
        display_name: str | None = None,
        status: CreditorStatus | None = None,
    ) -> "Creditor":
        candidate = replace(
            self,
            legal_name=self.legal_name if legal_name is None else legal_name,
            display_name=self.display_name if display_name is None else display_name,
            status=self.status if status is None else status,
        )
        return self if candidate == self else replace(candidate, updated_at=datetime.now(UTC))
