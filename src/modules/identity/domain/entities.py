from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from .enums import MembershipRole, MembershipStatus
from .exceptions import InvalidMembershipError


@dataclass(frozen=True, slots=True)
class Membership:
    id: UUID
    user_id: int
    tenant_id: UUID
    role: MembershipRole
    status: MembershipStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.id, UUID) or not isinstance(self.tenant_id, UUID):
            raise InvalidMembershipError("Identifiers must be UUIDs")
        if type(self.user_id) is not int or self.user_id <= 0:
            raise InvalidMembershipError("user_id must be a positive integer")
        try:
            object.__setattr__(self, "role", MembershipRole(self.role))
            object.__setattr__(self, "status", MembershipStatus(self.status))
        except (ValueError, TypeError) as exc:
            raise InvalidMembershipError("Invalid membership role or status") from exc
        for value in (self.created_at, self.updated_at):
            offset = value.utcoffset()
            if offset is None or offset.total_seconds() != 0:
                raise InvalidMembershipError("Timestamps must be timezone-aware UTC")

    @classmethod
    def create(cls, user_id: int, tenant_id: UUID, role: MembershipRole) -> "Membership":
        now = datetime.now(UTC)
        return cls(uuid4(), user_id, tenant_id, role, MembershipStatus.ACTIVE, now, now)

    @property
    def is_active(self) -> bool:
        return self.status == MembershipStatus.ACTIVE


@dataclass(frozen=True, slots=True)
class MembershipSummary:
    tenant_id: UUID
    tenant_name: str
    role: MembershipRole


@dataclass(frozen=True, slots=True)
class AuthenticatedIdentity:
    user_id: int
    username: str
