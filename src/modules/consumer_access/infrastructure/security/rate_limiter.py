import hashlib
import hmac

from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError

from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.identity.infrastructure.security.login_rate_limiter import SCRIPT


class RedisConsumerRateLimiter:
    def key(self, kind: str, value: str) -> str:
        secret = settings.CONSUMER_RATE_HMAC_KEY
        if (
            not isinstance(secret, str)
            or len(secret) < 32
            or secret
            in (settings.SECRET_KEY, settings.LOGIN_RATE_HMAC_KEY, settings.CUSTOMER_CPF_HMAC_KEY)
        ):
            raise ConsumerAccessError("rate_limiter_unavailable", 503)
        hashed = hmac.new(
            secret.encode(), f"consumer-access:v1:{kind}:{value}".encode(), hashlib.sha256
        ).hexdigest()
        return f"{settings.CACHES['default']['KEY_PREFIX']}:consumer-access:{kind}:{hashed}"

    def consume(self, identifier: str, origin: str, *, reading: bool = False) -> None:
        prefix = "read" if reading else "exchange"
        keys = [self.key(f"{prefix}-identifier", identifier), self.key(f"{prefix}-origin", origin)]
        if not settings.LOGIN_REDIS_URL:
            raise ConsumerAccessError("rate_limiter_unavailable", 503)
        try:
            with Redis.from_url(
                settings.LOGIN_REDIS_URL, socket_connect_timeout=2, socket_timeout=2
            ) as client:
                retry = int(
                    client.eval(
                        SCRIPT, 2, *keys, 120 if reading else 5, 300 if reading else 10, 300
                    )
                )
        except (RedisError, OSError, ValueError):
            raise ConsumerAccessError("rate_limiter_unavailable", 503) from None
        if retry > 0:
            raise ConsumerAccessError("rate_limited", 429, retry)
