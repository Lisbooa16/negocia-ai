from typing import Protocol

from modules.identity.domain.entities import AuthenticatedIdentity


class Authentication(Protocol):
    def authenticate(self, username: str, password: str) -> AuthenticatedIdentity | None: ...
