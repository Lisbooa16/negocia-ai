from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

import pytest

from modules.identity.domain.exceptions import LoginLimitedError, LoginUnavailableError
from modules.identity.infrastructure.django.models import Invitation
from modules.identity.infrastructure.security.invitation_rate_limiter import (
    RedisInvitationRateLimiter,
)
from modules.identity.infrastructure.security.login_rate_limiter import RedisLoginRateLimiter


@pytest.mark.parametrize("quota", ["manager", "tenant", "origin", "token"])
def test_independent_quotas(real_redis, settings, quota):
    setattr(settings, f"INVITATION_{quota.upper()}_LIMIT", 1)
    limiter = RedisInvitationRateLimiter()
    actor, tenant, token, origin = 1, uuid4().hex, uuid4().hex, uuid4().hex
    if quota in ("manager", "tenant"):
        limiter.issue(actor, tenant)
        with pytest.raises(LoginLimitedError) as caught:
            limiter.issue(
                actor if quota == "manager" else 2, tenant if quota == "tenant" else uuid4().hex
            )
    else:
        limiter.accept(token, origin)
        with pytest.raises(LoginLimitedError) as caught:
            limiter.accept(
                token if quota == "token" else uuid4().hex,
                origin if quota == "origin" else uuid4().hex,
            )
    assert caught.value.retry_after > 0


def test_expiry_and_namespaces(real_redis, settings):
    settings.INVITATION_ACCEPT_WINDOW_SECONDS = 1
    settings.INVITATION_TOKEN_LIMIT = 1
    limiter = RedisInvitationRateLimiter()
    token, origin = "secret-token", "192.0.2.1"
    key = limiter.key("token", token)
    limiter.accept(token, origin)
    assert 0 <= real_redis.ttl(key) <= 1
    assert token not in key and origin not in limiter.key("origin", origin)
    assert key != RedisLoginRateLimiter().key("token", token)
    deadline = monotonic() + 4
    while real_redis.exists(key):
        assert monotonic() < deadline
        sleep(0.03)
    limiter.accept(token, origin)


def test_atomic_limits_under_concurrency(real_redis, settings):
    settings.INVITATION_TOKEN_LIMIT = 3
    settings.INVITATION_ORIGIN_LIMIT = 100
    token = uuid4().hex

    def consume(_):
        try:
            RedisInvitationRateLimiter().accept(token, uuid4().hex)
            return True
        except LoginLimitedError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(consume, range(12))) == 3


def test_unavailable_redis_fails_closed(settings):
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    with pytest.raises(LoginUnavailableError):
        RedisInvitationRateLimiter().accept("digest", "origin")


def test_unconfigured_redis_fails_closed(settings):
    settings.LOGIN_REDIS_URL = ""
    with pytest.raises(LoginUnavailableError):
        RedisInvitationRateLimiter().accept("digest", "origin")


@pytest.mark.django_db
def test_acceptance_rate_limit_preserves_pending_token(
    world, login_client, settings, django_capture_on_commit_callbacks
):
    from django.core import mail
    from rest_framework.test import APIClient

    a, _, users, _ = world
    manager = login_client(users["ma"])
    with django_capture_on_commit_callbacks(execute=True):
        assert (
            manager.post(
                f"/api/v1/tenants/{a.id}/invitations/",
                {"email": "new@example.com", "role": "OPERATOR"},
                format="json",
            ).status_code
            == 202
        )
    raw = mail.outbox[-1].body.splitlines()[-1]
    settings.INVITATION_TOKEN_LIMIT = 1
    client = APIClient(enforce_csrf_checks=True)
    client.defaults["REMOTE_ADDR"] = uuid4().hex
    client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
    body = {"token": raw, "username": "bad space", "password": "Synthetically-Secure-983!"}
    url = "/api/v1/auth/invitations/accept/"
    assert client.post(url, body, format="json").status_code == 400
    body["username"] = "valid.identity"
    response = client.post(url, body, format="json")
    assert response.status_code == 429 and int(response["Retry-After"]) > 0
    assert Invitation.objects.get().status == "PENDING"
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    assert client.post(url, body, format="json").status_code == 503
    assert Invitation.objects.get().status == "PENDING"


@pytest.mark.django_db
def test_http_limits_and_unavailable_do_not_create_invitation(world, login_client, settings):
    a, _, users, _ = world
    manager = login_client(users["ma"])
    settings.INVITATION_MANAGER_LIMIT = 1
    url = f"/api/v1/tenants/{a.id}/invitations/"
    body = {"email": "person@example.com", "role": "OPERATOR"}
    assert manager.post(url, body, format="json").status_code == 202
    response = manager.post(url, body, format="json")
    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    assert Invitation.objects.count() == 1
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    assert manager.post(url, body, format="json").status_code == 503
    assert Invitation.objects.count() == 1
