from uuid import uuid4

import pytest

from modules.consumer_access.infrastructure.security.rate_limiter import RedisConsumerRateLimiter
from tests.integration.consumer_access.conftest import debt, login

CONSUME = RedisConsumerRateLimiter.consume
pytestmark = pytest.mark.django_db


def test_negotiation_quota_real_redis_and_csrf_order(world, consumer_client, settings, monkeypatch):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    monkeypatch.setattr(RedisConsumerRateLimiter, "consume", CONSUME)
    credential = consumer_client.cookies[settings.CONSUMER_COOKIE_NAME].value
    origin = f"synthetic-{uuid4().hex}"
    for _ in range(120):
        RedisConsumerRateLimiter().consume(credential, origin, reading=True)
    url = f"/api/v1/consumer/debts/{row.id}/negotiations/"
    response = consumer_client.post(
        url, {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()), REMOTE_ADDR=origin
    )
    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    consumer_client.credentials()
    assert (
        consumer_client.post(
            url, {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()), REMOTE_ADDR=origin
        ).status_code
        == 403
    )


def test_negotiation_redis_connection_failure_is_503(world, consumer_client, settings, monkeypatch):
    tenant, _, customer, *_ = world
    row = debt(tenant, customer)
    login(consumer_client, tenant, customer)
    monkeypatch.setattr(RedisConsumerRateLimiter, "consume", CONSUME)
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    response = consumer_client.post(
        f"/api/v1/consumer/debts/{row.id}/negotiations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )
    assert response.status_code == 503
    assert response.json() == {"code": "rate_limiter_unavailable"}
