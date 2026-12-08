import hashlib
import hmac

from django.conf import settings
from django.utils.crypto import salted_hmac
from redis import Redis
from redis.exceptions import RedisError

from modules.identity.domain.exceptions import LoginLimitedError, LoginUnavailableError

# Both independent counters are incremented, including successful/limited attempts.
# Expiry is set in the same Redis operation; repeated attempts never extend the window.
SCRIPT = """
local retry = 0
for i = 1, 2 do
    local count = redis.call('INCR', KEYS[i])
    if count == 1 then redis.call('EXPIRE', KEYS[i], ARGV[3]) end
    if count > tonumber(ARGV[i]) then
        retry = math.max(retry, 1, redis.call('TTL', KEYS[i]))
    end
end
return retry
"""


class RedisLoginRateLimiter:
    def __init__(self) -> None:
        self.url = settings.LOGIN_REDIS_URL
        self.secret = (
            settings.LOGIN_RATE_HMAC_KEY
            or salted_hmac(
                "negocia.login.rate-limit",
                "v1",
                algorithm="sha256",
            ).hexdigest()
        )

    def key(self, kind: str, value: str) -> str:
        digest = hmac.new(self.secret.encode(), f"{kind}:{value}".encode(), hashlib.sha256)
        return f"{settings.CACHES['default']['KEY_PREFIX']}:login:{kind}:{digest.hexdigest()}"

    def consume(self, identifier: str, origin: str) -> None:
        if not self.url:
            raise LoginUnavailableError("Login temporarily unavailable.")
        try:
            with Redis.from_url(self.url, socket_connect_timeout=2, socket_timeout=2) as client:
                retry = int(
                    client.eval(
                        SCRIPT,
                        2,
                        self.key("account", identifier.strip().casefold()),
                        self.key("origin", origin),
                        settings.LOGIN_ACCOUNT_LIMIT,
                        settings.LOGIN_ORIGIN_LIMIT,
                        settings.LOGIN_WINDOW_SECONDS,
                    )
                )
        except (RedisError, OSError) as exc:
            raise LoginUnavailableError("Login temporarily unavailable.") from exc
        if retry > 0:
            raise LoginLimitedError(retry)
