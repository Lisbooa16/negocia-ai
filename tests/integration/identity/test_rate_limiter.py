from concurrent.futures import ThreadPoolExecutor
from time import sleep
from uuid import uuid4

import pytest

from modules.identity.domain.exceptions import LoginLimitedError, LoginUnavailableError
from modules.identity.infrastructure.security.login_rate_limiter import RedisLoginRateLimiter


def test_account_limit_normalization_and_origin_independence(real_redis, settings):
    settings.LOGIN_ACCOUNT_LIMIT = 2
    limiter = RedisLoginRateLimiter()
    for value in ("Alice", " ALICE "):
        limiter.consume(value, uuid4().hex)
    with pytest.raises(LoginLimitedError) as limited:
        limiter.consume("alice", uuid4().hex)
    assert 0 < limited.value.retry_after <= settings.LOGIN_WINDOW_SECONDS
    limiter.consume("bob", uuid4().hex)
    assert real_redis.get(limiter.key("account", "alice")) == b"3"
    assert "alice" not in limiter.key("account", "alice")


def test_origin_limit_independent_accounts(real_redis, settings):
    settings.LOGIN_ORIGIN_LIMIT = 2
    limiter = RedisLoginRateLimiter()
    limiter.consume("alice", "192.0.2.10")
    limiter.consume("bob", "192.0.2.10")
    with pytest.raises(LoginLimitedError):
        limiter.consume("charlie", "192.0.2.10")
    limiter.consume("charlie", "192.0.2.11")
    assert "192.0.2.10" not in limiter.key("origin", "192.0.2.10")


def test_atomic_concurrency(real_redis, settings):
    settings.LOGIN_ACCOUNT_LIMIT = 5
    settings.LOGIN_ORIGIN_LIMIT = 100

    def attempt(_):
        try:
            RedisLoginRateLimiter().consume("alice", "192.0.2.10")
            return "allowed"
        except LoginLimitedError:
            return "limited"

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(attempt, range(20)))
    assert outcomes.count("allowed") == 5
    key = RedisLoginRateLimiter().key("account", "alice")
    assert real_redis.get(key) == b"20" and real_redis.ttl(key) > 0


def test_counter_expires(real_redis, settings):
    settings.LOGIN_WINDOW_SECONDS = 1
    settings.LOGIN_ACCOUNT_LIMIT = 1
    limiter = RedisLoginRateLimiter()
    limiter.consume("alice", "192.0.2.10")
    sleep(1.1)
    limiter.consume("alice", "192.0.2.10")
    assert real_redis.get(limiter.key("account", "alice")) == b"1"


def test_missing_redis_fails_closed(settings):
    settings.LOGIN_REDIS_URL = ""
    with pytest.raises(LoginUnavailableError):
        RedisLoginRateLimiter().consume("alice", "192.0.2.10")


def test_limit_remains_enforced_in_last_fraction_of_second(real_redis, settings):
    settings.LOGIN_ACCOUNT_LIMIT = 1
    limiter = RedisLoginRateLimiter()
    limiter.consume("alice", "192.0.2.10")
    key = limiter.key("account", "alice")
    real_redis.pexpire(key, 400)
    assert real_redis.ttl(key) == 0
    with pytest.raises(LoginLimitedError) as error:
        limiter.consume("alice", "192.0.2.10")
    assert error.value.retry_after == 1
    assert real_redis.pttl(key) <= 400


@pytest.mark.django_db
def test_forwarded_header_does_not_change_origin(real_redis, settings):
    from rest_framework.test import APIClient

    settings.LOGIN_ORIGIN_LIMIT = 1
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    for index, expected in enumerate((403, 429)):
        response = client.post(
            "/api/v1/auth/login/",
            {"username": uuid4().hex, "password": "secret"},
            format="json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_X_FORWARDED_FOR=f"192.0.2.{index}",
        )
        assert response.status_code == expected
