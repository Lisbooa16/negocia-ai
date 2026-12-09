from typing import Protocol
from uuid import UUID

from modules.identity.domain.entities import Membership
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.tenancy.application.tenant_context import TenantContext


class MembershipManagement(Protocol):
    def update(
        self,
        context: TenantContext,
        membership_id: UUID,
        role: MembershipRole | None,
        status: MembershipStatus | None,
    ) -> Membership: ...
