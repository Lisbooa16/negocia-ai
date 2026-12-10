from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError

from modules.debts.domain.import_errors import ImportFailureError
from modules.identity.infrastructure.security.login_rate_limiter import (
    SCRIPT,
    RedisLoginRateLimiter,
)


class RedisImportRateLimiter(RedisLoginRateLimiter):
    def key(self, kind: str, value: str) -> str:
        return super().key(kind, value).replace(":login:", ":portfolio-import:")

    def consume_import(self, actor: int, tenant: str) -> None:
        if not self.url:
            raise ImportFailureError("import_limiter_unavailable", 503)
        try:
            with Redis.from_url(self.url, socket_connect_timeout=2, socket_timeout=2) as client:
                retry = int(
                    client.eval(
                        SCRIPT,
                        2,
                        self.key("actor", str(actor)),
                        self.key("tenant", tenant),
                        settings.IMPORT_RATE_LIMIT_ACTOR,
                        settings.IMPORT_RATE_LIMIT_TENANT,
                        settings.IMPORT_RATE_LIMIT_WINDOW_SECONDS,
                    )
                )
        except (RedisError, OSError):
            raise ImportFailureError("import_limiter_unavailable", 503) from None
        if retry:
            raise ImportFailureError("import_limited", 429, retry)
