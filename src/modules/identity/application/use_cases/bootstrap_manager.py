from modules.identity.application.ports.membership_repository import MembershipRepository
from modules.identity.domain.entities import Membership


class BootstrapManager:
    def __init__(self, memberships: MembershipRepository) -> None:
        self.memberships = memberships

    def execute(self, tenant_slug: str, username: str, actor_ref: str | None = None) -> Membership:
        return self.memberships.bootstrap_manager(tenant_slug, username, actor_ref)
