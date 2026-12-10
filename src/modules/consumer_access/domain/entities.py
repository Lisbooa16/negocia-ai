"""Consumer identities are independent of staff and carry no credentials."""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID


class ConsumerAccessError(Exception):
    """Sanitized application failure; never include submitted evidence or credentials."""

    def __init__(self, code: str = "invalid_credentials", status: int = 403, retry: int = 0):
        self.code, self.status, self.retry = code, status, retry
        super().__init__(code)


def uuid_required(*values: UUID) -> None:
    if any(not isinstance(value, UUID) for value in values):
        raise ValueError("UUID required")


def utc_required(*values: datetime) -> None:
    if any(
        not isinstance(value, datetime) or value.utcoffset() != timedelta(0) for value in values
    ):
        raise ValueError("UTC timestamp required")


class VerificationStatus(StrEnum):
    VERIFIED = "VERIFIED"
    REVOKED = "REVOKED"


class VerificationMethod(StrEnum):
    EXTERNAL_IDENTITY = "EXTERNAL_IDENTITY"


class GrantStatus(StrEnum):
    ISSUED = "ISSUED"
    CONSUMED = "CONSUMED"
    REVOKED = "REVOKED"


@dataclass(frozen=True, slots=True)
class ConsumerPrincipal:
    tenant_id: UUID
    customer_id: UUID
    verification_id: UUID
    grant_id: UUID
    session_id: UUID

    def __post_init__(self) -> None:
        uuid_required(
            self.tenant_id, self.customer_id, self.verification_id, self.grant_id, self.session_id
        )


@dataclass(frozen=True, slots=True)
class ConsumerVerification:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    provider: str
    evidence_reference: str = field(repr=False)
    verified_at: datetime
    expires_at: datetime
    verification_method: VerificationMethod = VerificationMethod.EXTERNAL_IDENTITY
    status: VerificationStatus = VerificationStatus.VERIFIED
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        uuid_required(self.id, self.tenant_id, self.customer_id)
        utc_required(self.verified_at, self.expires_at)
        if self.expires_at <= self.verified_at:
            raise ValueError("Invalid validity interval")
        for value in (self.provider, self.evidence_reference):
            if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value):
                raise ValueError("Opaque technical reference required")
        if not isinstance(self.status, VerificationStatus) or not isinstance(
            self.verification_method, VerificationMethod
        ):
            raise ValueError("Invalid verification catalog")
        if (self.status == VerificationStatus.REVOKED) != (self.revoked_at is not None):
            raise ValueError("Invalid revocation state")
        if self.revoked_at is not None:
            utc_required(self.revoked_at)
            if self.revoked_at < self.verified_at:
                raise ValueError("Invalid revocation time")


@dataclass(frozen=True, slots=True)
class ConsumerGrant:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    verification_id: UUID
    token_digest: str = field(repr=False)
    issued_at: datetime
    expires_at: datetime
    status: GrantStatus = GrantStatus.ISSUED
    consumed_at: datetime | None = None
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        uuid_required(self.id, self.tenant_id, self.customer_id, self.verification_id)
        utc_required(self.issued_at, self.expires_at)
        if not re.fullmatch(r"[0-9a-f]{64}", self.token_digest):
            raise ValueError("Invalid digest")
        if self.expires_at <= self.issued_at or not isinstance(self.status, GrantStatus):
            raise ValueError("Invalid grant")
        if (self.status == GrantStatus.REVOKED) != (self.revoked_at is not None):
            raise ValueError("Invalid revocation state")
        if self.status == GrantStatus.ISSUED and self.consumed_at is not None:
            raise ValueError("Invalid consumption state")
        if self.status == GrantStatus.CONSUMED and self.consumed_at is None:
            raise ValueError("Invalid consumption state")
        for value in (self.consumed_at, self.revoked_at):
            if value is not None:
                utc_required(value)
                if value < self.issued_at:
                    raise ValueError("Invalid grant timestamp")
        if self.consumed_at is not None and self.consumed_at >= self.expires_at:
            raise ValueError("Expired consumption")
        if self.consumed_at and self.revoked_at and self.revoked_at < self.consumed_at:
            raise ValueError("Invalid revocation time")


@dataclass(frozen=True, slots=True)
class ConsumerSession:
    id: UUID
    tenant_id: UUID
    customer_id: UUID
    verification_id: UUID
    grant_id: UUID
    session_digest: str = field(repr=False)
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        uuid_required(
            self.id, self.tenant_id, self.customer_id, self.verification_id, self.grant_id
        )
        utc_required(self.created_at, self.expires_at)
        if self.expires_at <= self.created_at or not re.fullmatch(
            r"[0-9a-f]{64}", self.session_digest
        ):
            raise ValueError("Invalid session")
        if self.revoked_at is not None:
            utc_required(self.revoked_at)
            if self.revoked_at < self.created_at:
                raise ValueError("Invalid revocation time")
