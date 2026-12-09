import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from .enums import MembershipRole


class InvalidInvitationError(ValueError):
    pass


def normalize_email(value: str) -> str:
    """ASCII identity policy: no provider aliases or locale-dependent case mapping."""
    value = value.strip().lower()
    if (
        not value.isascii()
        or len(value) > 254
        or not re.fullmatch(
            r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}",
            value,
        )
    ):
        raise InvalidInvitationError("Invalid email.")
    local, domain = value.rsplit("@", 1)
    if (
        len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in domain.split(".")
        )
    ):
        raise InvalidInvitationError("Invalid email.")
    return value


class InvitationStatus(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REVOKED = "REVOKED"


@dataclass(frozen=True, slots=True)
class Invitation:
    id: UUID
    tenant_id: UUID
    email: str
    role: MembershipRole
    token_digest: str
    status: InvitationStatus
    created_at: datetime
    expires_at: datetime
    invited_by: int
    accepted_by: int | None = None
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, UUID) or not isinstance(self.tenant_id, UUID):
            raise InvalidInvitationError("UUID required.")
        if type(self.invited_by) is not int or self.invited_by <= 0:
            raise InvalidInvitationError("Invalid inviter.")
        if self.accepted_by is not None and (
            type(self.accepted_by) is not int or self.accepted_by <= 0
        ):
            raise InvalidInvitationError("Invalid recipient.")
        if (self.status == InvitationStatus.ACCEPTED) != (self.accepted_by is not None):
            raise InvalidInvitationError("Invalid acceptance identity.")
        if self.email != normalize_email(self.email):
            raise InvalidInvitationError("Normalized email required.")
        if not isinstance(self.role, MembershipRole) or not isinstance(
            self.status, InvitationStatus
        ):
            raise InvalidInvitationError("Invalid catalog value.")
        if not re.fullmatch(r"[0-9a-f]{64}", self.token_digest):
            raise InvalidInvitationError("Invalid digest.")
        for timestamp in (self.created_at, self.expires_at, self.accepted_at, self.revoked_at):
            if timestamp is not None:
                offset = timestamp.utcoffset()
                if offset is None or offset.total_seconds() != 0:
                    raise InvalidInvitationError("UTC required.")
        if (
            self.accepted_at is not None
            and not self.created_at <= self.accepted_at < self.expires_at
        ):
            raise InvalidInvitationError("Invalid acceptance time.")
        if self.revoked_at is not None and self.revoked_at < self.created_at:
            raise InvalidInvitationError("Invalid revocation time.")
        if self.expires_at <= self.created_at:
            raise InvalidInvitationError("Invalid expiry.")
        if (self.status == InvitationStatus.ACCEPTED) != (self.accepted_at is not None):
            raise InvalidInvitationError("Invalid acceptance timestamp.")
        if (self.status == InvitationStatus.REVOKED) != (self.revoked_at is not None):
            raise InvalidInvitationError("Invalid revocation timestamp.")

    def accept(self, now: datetime, user_id: int) -> "Invitation":
        if self.status != InvitationStatus.PENDING or now >= self.expires_at:
            raise InvalidInvitationError("Invitation unavailable.")
        return replace(self, status=InvitationStatus.ACCEPTED, accepted_at=now, accepted_by=user_id)

    def revoke(self, now: datetime) -> "Invitation":
        if self.status != InvitationStatus.PENDING:
            raise InvalidInvitationError("Invitation unavailable.")
        return replace(self, status=InvitationStatus.REVOKED, revoked_at=now)
