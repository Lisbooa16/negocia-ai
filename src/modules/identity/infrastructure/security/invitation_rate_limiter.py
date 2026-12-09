from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError

from modules.identity.domain.exceptions import InvitationLimitedError, InvitationUnavailableError
from modules.identity.infrastructure.security.login_rate_limiter import (
    SCRIPT,
    RedisLoginRateLimiter,
)


class RedisInvitationRateLimiter(RedisLoginRateLimiter):
    def key(self, kind: str, value: str) -> str:
        return super().key(kind, value).replace(":login:", ":invitation:")

    def issue(self, actor: int, tenant: str) -> None:
        self._consume(
            "manager",
            str(actor),
            "tenant",
            tenant,
            settings.INVITATION_MANAGER_LIMIT,
            settings.INVITATION_TENANT_LIMIT,
            settings.INVITATION_ISSUE_WINDOW_SECONDS,
        )

    def accept(self, digest: str, origin: str) -> None:
        self._consume(
            "token",
            digest,
            "origin",
            origin,
            settings.INVITATION_TOKEN_LIMIT,
            settings.INVITATION_ORIGIN_LIMIT,
            settings.INVITATION_ACCEPT_WINDOW_SECONDS,
        )

    def _consume(self, first, value, second, other, first_limit, second_limit, window):
        if not self.url:
            raise InvitationUnavailableError()
        try:
            with Redis.from_url(self.url, socket_connect_timeout=2, socket_timeout=2) as client:
                retry = int(
                    client.eval(
                        SCRIPT,
                        2,
                        self.key(first, value),
                        self.key(second, other),
                        first_limit,
                        second_limit,
                        window,
                    )
                )
        except (RedisError, OSError) as exc:
            raise InvitationUnavailableError() from exc
        if retry:
            raise InvitationLimitedError(retry)
