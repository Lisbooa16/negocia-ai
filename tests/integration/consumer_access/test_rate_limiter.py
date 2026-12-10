from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.security.credentials import generate_grant
from modules.consumer_access.infrastructure.security.rate_limiter import RedisConsumerRateLimiter


@pytest.fixture
def limiter(settings):
    if not settings.LOGIN_REDIS_URL:
        pytest.skip("Requires real Redis 7.4")
    settings.CONSUMER_RATE_HMAC_KEY = "synthetic-consumer-rate-key-000001"
    settings.CACHES = {"default": {**settings.CACHES["default"], "KEY_PREFIX": uuid4().hex}}
    result = RedisConsumerRateLimiter()
    yield result
    with Redis.from_url(settings.LOGIN_REDIS_URL) as client:
        keys = list(
            client.scan_iter(f"{settings.CACHES['default']['KEY_PREFIX']}:consumer-access:*")
        )
        if keys:
            client.delete(*keys)


def test_real_redis_atomic_identifier_quota_and_ttl(limiter, settings):
    barrier = Barrier(6)
    token = generate_grant()

    def attempt():
        barrier.wait(10)
        try:
            limiter.consume(token, uuid4().hex)
            return 200
        except ConsumerAccessError as exc:
            assert exc.retry > 0
            return exc.status

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: attempt(), range(6)))
    assert sorted(results) == [200] * 5 + [429]
    key = limiter.key("exchange-identifier", token)
    assert token not in key and ":login:" not in key
    with Redis.from_url(settings.LOGIN_REDIS_URL) as client:
        assert int(client.get(key)) == 6
        assert 0 < client.ttl(key) <= 300


def test_origin_quota_and_read_namespace(limiter):
    for _ in range(10):
        limiter.consume(generate_grant(), "synthetic-origin")
    with pytest.raises(ConsumerAccessError) as error:
        limiter.consume(generate_grant(), "synthetic-origin")
    assert error.value.status == 429
    limiter.consume(generate_grant(), "synthetic-origin", reading=True)


def test_redis_outage_fails_closed(limiter, monkeypatch):
    def fail(*args, **kwargs):
        raise RedisConnectionError("synthetic")

    with monkeypatch.context() as patch:
        patch.setattr(Redis, "from_url", fail)
        with pytest.raises(ConsumerAccessError) as error:
            limiter.consume(generate_grant(), "synthetic-origin")
    assert error.value.status == 503


@pytest.mark.parametrize("key", ["", "too-short"])
def test_no_rate_secret_fallback(settings, key):
    settings.CONSUMER_RATE_HMAC_KEY = key
    with pytest.raises(ConsumerAccessError):
        RedisConsumerRateLimiter().key("exchange", "arbitrary")
