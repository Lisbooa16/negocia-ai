from datetime import timedelta
from uuid import uuid4

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone
from rest_framework.test import APIClient

from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.security.login_rate_limiter import RedisLoginRateLimiter

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db


def test_csrf_anonymous_no_cache():
    client = APIClient(enforce_csrf_checks=True)
    response = client.get("/api/v1/auth/csrf/")
    assert response.status_code == 200 and len(response.json()["csrf_token"]) == 64
    assert "no-store" in response["Cache-Control"]
    assert "csrftoken" in response.cookies


@pytest.mark.parametrize("csrf", [None, "invalid"])
def test_login_requires_anonymous_csrf(csrf):
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/v1/auth/csrf/")
    response = client.post(
        "/api/v1/auth/login/",
        {"username": "user", "password": "secret"},
        format="json",
        **({"HTTP_X_CSRFTOKEN": csrf} if csrf else {}),
    )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


def test_login_rotation_logout_invalidated(world, login_client):
    _, _, users, _ = world
    client = login_client(users["ma"])
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    old_csrf = client.cookies["csrftoken"].value
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": users["ma"].username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200
    assert client.cookies[settings.SESSION_COOKIE_NAME].value != key
    assert client.cookies["csrftoken"].value != old_csrf
    assert set(response.json()) == {"username", "authenticated"}
    assert response.cookies[settings.SESSION_COOKIE_NAME]["httponly"]
    assert response.cookies[settings.SESSION_COOKIE_NAME]["samesite"] == "Lax"
    assert not Session.objects.filter(session_key=key).exists()
    client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
    current_key = client.cookies[settings.SESSION_COOKIE_NAME].value
    assert Session.objects.filter(session_key=current_key).exists()
    assert client.post("/api/v1/auth/logout/").status_code == 204
    assert not Session.objects.filter(session_key=current_key).exists()
    client.cookies[settings.SESSION_COOKIE_NAME] = current_key
    assert client.get("/api/v1/auth/me/").status_code == 403


def test_anonymous_session_rotates(world, real_redis):
    _, _, users, _ = world
    client = APIClient(enforce_csrf_checks=True)
    session = client.session
    session["pre_login"] = True
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
    key = session.session_key
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": users["ma"].username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200
    assert client.cookies[settings.SESSION_COOKIE_NAME].value != key
    assert not Session.objects.filter(session_key=key).exists()


def test_credential_failures_equivalent(world, real_redis, caplog):
    _, _, users, _ = world
    responses = []
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    for username in (users["ma"].username, users["inactive"].username, uuid4().hex):
        response = client.post(
            "/api/v1/auth/login/",
            {"username": username, "password": "incorrect-secret"},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code == 403
        responses.append(response.json())
        assert username not in caplog.text
    assert responses[0] == responses[1] == responses[2]
    assert "incorrect-secret" not in caplog.text


@pytest.mark.parametrize(
    "payload", [{}, {"username": "u"}, {"username": "u", "password": "p", "role": "MANAGER"}]
)
def test_login_invalid_payload(payload):
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    assert (
        client.post(
            "/api/v1/auth/login/", payload, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 400
    )


def test_me_filters_and_no_membership(world, login_client):
    a, b, users, _ = world
    client = login_client(users["dual"])
    response = client.get("/api/v1/auth/me/")
    assert response.status_code == 200
    assert {row["role"] for row in response.json()["memberships"]} == {"MANAGER", "OPERATOR"}
    Membership.objects.filter(user=users["dual"], tenant_id=b.id).update(status="INACTIVE")
    assert len(client.get("/api/v1/auth/me/").json()["memberships"]) == 1
    from modules.tenancy.infrastructure.django.models import Tenant

    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    assert client.get("/api/v1/auth/me/").json()["memberships"] == []
    assert login_client(users["none"]).get("/api/v1/auth/me/").json()["memberships"] == []


def test_expiry_and_unauthenticated(world, login_client):
    client = login_client(world[2]["ma"])
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    Session.objects.filter(session_key=key).update(
        expire_date=timezone.now() - timedelta(seconds=1)
    )
    assert client.get("/api/v1/auth/me/").status_code == 403
    assert APIClient().get("/api/v1/auth/me/").status_code == 403


def test_logout_csrf(world, login_client):
    client = login_client(world[2]["ma"])
    client.credentials()
    assert client.post("/api/v1/auth/logout/").status_code == 403
    assert client.get("/api/v1/auth/me/").status_code == 200


def test_redis_unavailable_returns_503(settings):
    settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": "synthetic", "password": "secret"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 503
    assert "redis" not in response.json()["detail"].lower()


def test_login_http_rate_limit(real_redis, settings):
    settings.LOGIN_ACCOUNT_LIMIT = 1
    username = uuid4().hex
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    for expected in (403, 429):
        response = client.post(
            "/api/v1/auth/login/",
            {"username": username, "password": "secret"},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code == expected
    assert int(response["Retry-After"]) > 0
    key = RedisLoginRateLimiter().key("account", username)
    assert 0 < real_redis.ttl(key) <= settings.LOGIN_WINDOW_SECONDS


def test_successful_login_consumes_quota(world, login_client, settings):
    settings.LOGIN_ACCOUNT_LIMIT = 1
    user = world[2]["ma"]
    client = login_client(user)
    response = client.post(
        "/api/v1/auth/login/", {"username": user.username, "password": PASSWORD}, format="json"
    )
    assert response.status_code == 429


def test_user_deactivated_after_password_check_is_rejected(world, real_redis, monkeypatch, caplog):
    from modules.identity.infrastructure.authentication.django_authentication import (
        DjangoAuthentication,
    )
    from modules.identity.infrastructure.django.models import User

    user = world[2]["ma"]
    authenticate = DjangoAuthentication.authenticate

    def deactivate(self, username, password):
        identity = authenticate(self, username, password)
        User.objects.filter(pk=user.pk).update(is_active=False)
        return identity

    monkeypatch.setattr(DjangoAuthentication, "authenticate", deactivate)
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": user.username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 403
    assert response.json() == {"code": "invalid_credentials", "detail": "Invalid credentials."}
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert '"result": "rejected"' in caplog.text


def test_password_change_after_authentication_cannot_create_usable_session(
    world,
    real_redis,
    monkeypatch,
):
    from modules.identity.infrastructure.authentication.django_authentication import (
        DjangoAuthentication,
    )
    from modules.identity.infrastructure.django.models import User

    user = world[2]["ma"]
    authenticate = DjangoAuthentication.authenticate

    def change_password(self, username, password):
        identity = authenticate(self, username, password)
        assert identity is not None
        current = User.objects.get(pk=user.pk)
        current.set_password("replacement-synthetic-password-921!")
        current.save(update_fields=["password"])
        return identity

    monkeypatch.setattr(DjangoAuthentication, "authenticate", change_password)
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": user.username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 403
    assert response.json() == {"code": "invalid_credentials", "detail": "Invalid credentials."}
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert client.get("/api/v1/auth/me/").status_code == 403


def test_password_change_after_revalidation_invalidates_new_session(
    world,
    real_redis,
    monkeypatch,
):
    from modules.identity.infrastructure.authentication import django_authentication
    from modules.identity.infrastructure.django.models import User

    user = world[2]["ma"]
    django_login = django_authentication.login

    def change_password_then_login(request, verified_user):
        current = User.objects.get(pk=user.pk)
        current.set_password("replacement-synthetic-password-921!")
        current.save(update_fields=["password"])
        django_login(request, verified_user)

    monkeypatch.setattr(django_authentication, "login", change_password_then_login)
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login/",
        {"username": user.username, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200
    key = client.cookies[settings.SESSION_COOKIE_NAME].value
    session = Session.objects.get(session_key=key)
    assert session.get_decoded()["_auth_user_hash"] == user.get_session_auth_hash()
    assert client.get("/api/v1/auth/me/").status_code == 403
    assert not Session.objects.filter(session_key=key).exists()
