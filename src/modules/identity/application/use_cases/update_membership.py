from uuid import UUID

from modules.identity.application.ports.membership_management import MembershipManagement
from modules.identity.domain.entities import Membership
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.tenancy.application.tenant_context import TenantContext, require_context


class UpdateMembership:
    def __init__(self, memberships: MembershipManagement) -> None:
        self.memberships = memberships

    def execute(
        self,
        context: TenantContext,
        membership_id: UUID,
        role: MembershipRole | None = None,
        status: MembershipStatus | None = None,
    ) -> Membership:
        require_context(context)
        return self.memberships.update(context, membership_id, role, status)
