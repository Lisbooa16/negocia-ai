from uuid import UUID

from modules.identity.application.ports.membership_repository import MembershipRepository
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.domain.permissions import permits
from modules.tenancy.application.tenant_context import TenantContext


class ResolveAuthenticatedContext:
    def __init__(self, memberships: MembershipRepository) -> None:
        self.memberships = memberships

    def execute(self, user_id: int, tenant_id: UUID | str, action: str) -> TenantContext:
        try:
            selected = tenant_id if isinstance(tenant_id, UUID) else UUID(tenant_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise AccessDeniedError() from exc
        if type(user_id) is not int or user_id <= 0:
            raise AccessDeniedError()
        membership = self.memberships.get_active(user_id, selected)
        if membership is None or not membership.is_active:
            raise AccessDeniedError()
        if membership.user_id != user_id or membership.tenant_id != selected:
            raise AccessDeniedError()
        if not permits(membership.role, action):
            raise AccessDeniedError("role")
        return TenantContext(selected, actor_id=user_id)
