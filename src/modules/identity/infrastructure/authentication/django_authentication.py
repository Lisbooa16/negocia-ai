from django.contrib.auth import authenticate

from modules.identity.domain.entities import AuthenticatedIdentity


class DjangoAuthentication:
    def authenticate(self, username: str, password: str) -> AuthenticatedIdentity | None:
        user = authenticate(username=username, password=password)
        if user is None or not user.is_active:
            return None
        return AuthenticatedIdentity(user.pk, user.username)
