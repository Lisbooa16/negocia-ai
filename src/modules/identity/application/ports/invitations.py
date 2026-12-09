from typing import Protocol

from modules.identity.domain.enums import MembershipRole
from modules.tenancy.application.tenant_context import TenantContext


class Invitations(Protocol):
    def create(self, context: TenantContext, email: str, role: MembershipRole) -> None: ...

    def accept(
        self,
        token: str,
        actor_id: int | None = None,
        username: str | None = None,
        password: str | None = None,
    ) -> None: ...
