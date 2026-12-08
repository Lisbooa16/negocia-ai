from modules.identity.application.ports.authentication import Authentication
from modules.identity.application.ports.login_rate_limiter import LoginRateLimiter
from modules.identity.domain.entities import AuthenticatedIdentity
from modules.identity.domain.exceptions import InvalidCredentialsError


class AuthenticateUser:
    def __init__(self, authentication: Authentication, limiter: LoginRateLimiter) -> None:
        self.authentication, self.limiter = authentication, limiter

    def execute(self, username: str, password: str, origin: str) -> AuthenticatedIdentity:
        self.limiter.consume(username.strip().casefold(), origin)
        identity = self.authentication.authenticate(username, password)
        if identity is None:
            raise InvalidCredentialsError("Invalid credentials.")
        return identity
