import hashlib
import hmac

from django.conf import settings
from redis import Redis, RedisError
from rest_framework.exceptions import APIException, Throttled


class ReportingUnavailable(APIException):
    status_code = 503
    default_detail = "Reporting temporarily unavailable"
    default_code = "reporting_unavailable"


def consume(user_id, tenant_id):
    """Thirty reports per actor/tenant/minute; no raw identifiers in Redis keys."""
    if not settings.LOGIN_REDIS_URL:
        raise ReportingUnavailable()
    digest = hmac.new(
        settings.SECRET_KEY.encode(), f"reporting-v1:{user_id}:{tenant_id}".encode(), hashlib.sha256
    ).hexdigest()
    script = "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return {n,redis.call('TTL',KEYS[1])}"
    try:
        client = Redis.from_url(
            settings.LOGIN_REDIS_URL, socket_timeout=2, socket_connect_timeout=2
        )
        try:
            result = client.eval(script, 1, f"negocia:reporting:v1:{digest}")
        finally:
            client.close()
    except (RedisError, ValueError):
        raise ReportingUnavailable() from None
    if not isinstance(result, (list, tuple)) or len(result) != 2:
        raise ReportingUnavailable()
    count, ttl = result
    if type(count) is not int or type(ttl) is not int or count < 1 or not 0 <= ttl <= 60:
        raise ReportingUnavailable()
    if count > 30:
        raise Throttled(wait=max(1, ttl))
