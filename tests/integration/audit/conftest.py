import pytest
from django.conf import settings
from rest_framework.test import APIClient

from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Creditor, Tenant
from modules.tenancy.infrastructure.repositories.django_creditor_repository import (
    DjangoCreditorRepository,
)
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

PASSWORD = "synthetic-password-739!"


@pytest.fixture(autouse=True)
def isolated_rate_keys(settings):
    from uuid import uuid4

    settings.LOGIN_RATE_HMAC_KEY = uuid4().hex


@pytest.fixture
def real_redis():
    if not settings.LOGIN_REDIS_URL:
        pytest.skip("Requires dedicated TEST_REDIS_URL; no production/LocMem fallback")
    from redis import Redis

    client = Redis.from_url(settings.LOGIN_REDIS_URL)
    client.ping()
    return client


@pytest.fixture
def login_client(real_redis):
    def authenticate(user, password=PASSWORD):
        # Each test has a distinct origin/identifier. No flushdb or global cleanup.
        from uuid import uuid4

        client = APIClient(enforce_csrf_checks=True)
        client.defaults["REMOTE_ADDR"] = str(uuid4())
        token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
        response = client.post(
            "/api/v1/auth/login/",
            {"username": user.username, "password": password},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code == 200, response.content
        client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
        return client

    return authenticate


@pytest.fixture
def world(db):
    from uuid import uuid4

    tenants = DjangoTenantRepository()
    creditors = DjangoCreditorRepository()
    a, b = [
        tenants.create(Tenant.create(name, f"{name.lower()}-{uuid4().hex}"))
        for name in ("Alfa", "Beta")
    ]
    users = {}
    for name in ("ma", "oa", "mb", "ob", "none", "inactive", "disabled", "dual", "super"):
        users[name] = User.objects.create_user(
            f"{name}-{uuid4().hex}",
            password=PASSWORD,
            is_active=name != "inactive",
            is_superuser=name == "super",
            is_staff=name == "super",
        )
    for name, tenant, role in [
        ("ma", a, "MANAGER"),
        ("oa", a, "OPERATOR"),
        ("mb", b, "MANAGER"),
        ("ob", b, "OPERATOR"),
        ("inactive", a, "MANAGER"),
        ("disabled", a, "MANAGER"),
        ("dual", a, "MANAGER"),
        ("dual", b, "OPERATOR"),
    ]:
        Membership.objects.create(
            user=users[name],
            tenant_id=tenant.id,
            role=role,
            status="INACTIVE" if name == "disabled" else "ACTIVE",
        )
    rows = {}
    for label, tenant in [("a", a), ("b", b)]:
        rows[label] = [
            creditors.create(
                TenantContext(tenant.id), Creditor.create(tenant.id, f"bank-{i}", f"Bank {i}")
            )
            for i in range(2)
        ]
    return a, b, users, rows
