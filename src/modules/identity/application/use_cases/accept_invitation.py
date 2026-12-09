from modules.identity.application.ports.invitations import Invitations


class AcceptInvitation:
    def __init__(self, invitations: Invitations) -> None:
        self.invitations = invitations

    def execute(
        self,
        token: str,
        actor_id: int | None = None,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self.invitations.accept(token, actor_id, username, password)
