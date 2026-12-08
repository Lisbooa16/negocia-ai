from django.contrib.auth import authenticate, login
from django.http import HttpRequest
from django.utils.crypto import constant_time_compare

from modules.identity.domain.entities import AuthenticatedIdentity
from modules.identity.domain.exceptions import InvalidCredentialsError
from modules.identity.infrastructure.django.models import User


class DjangoAuthentication:
    def __init__(self) -> None:
        # Request-local snapshot returned by Django, including its verified credentials/backend.
        self._verified_user: User | None = None

    def authenticate(self, username: str, password: str) -> AuthenticatedIdentity | None:
        self._verified_user = None
        user = authenticate(username=username, password=password)
        if user is None or not user.is_active:
            return None
        self._verified_user = user
        return AuthenticatedIdentity(user.pk, user.username)

    def establish_session(self, request: HttpRequest, identity: AuthenticatedIdentity) -> None:
        user = self._verified_user
        if user is None or user.pk != identity.user_id:
            raise InvalidCredentialsError("Invalid credentials.")
        current = User.objects.filter(pk=user.pk, is_active=True).first()
        if current is None or not constant_time_compare(
            user.get_session_auth_hash(),
            current.get_session_auth_hash(),
        ):
            raise InvalidCredentialsError("Invalid credentials.")
        # Never replace the verified instance with the fresh row: a password change
        # after the check must invalidate the session on Django's next authentication.
        previous_key = request.session.session_key
        login(request, user)
        if request.session.session_key == previous_key:
            request.session.cycle_key()
