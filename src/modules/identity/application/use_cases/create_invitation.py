from modules.identity.application.ports.invitations import Invitations
from modules.identity.domain.enums import MembershipRole
from modules.identity.domain.invitations import normalize_email
from modules.tenancy.application.tenant_context import TenantContext, require_context


class CreateInvitation:
    def __init__(self, invitations: Invitations) -> None:
        self.invitations = invitations

    def execute(self, context: TenantContext, email: str, role: MembershipRole) -> None:
        require_context(context)
        self.invitations.create(context, normalize_email(email), MembershipRole(role))
