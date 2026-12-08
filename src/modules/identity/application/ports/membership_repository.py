from typing import Protocol
from uuid import UUID

from modules.identity.domain.entities import Membership, MembershipSummary


class MembershipRepository(Protocol):
    def get_active(self, user_id: int, tenant_id: UUID) -> Membership | None:
        """Read PostgreSQL truth including active user, membership and tenant."""
        ...

    def list_active(self, user_id: int) -> list[MembershipSummary]: ...

    def bootstrap_manager(
        self, tenant_slug: str, username: str, actor_ref: str | None = None
    ) -> Membership:
        """Atomic first-manager provisioning; existing active manager is idempotent."""
        ...
