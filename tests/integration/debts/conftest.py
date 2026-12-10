from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from modules.debts.application.use_cases.create_customer import CreateCustomer
from modules.debts.infrastructure.repositories.django_customer_repository import (
    DjangoCustomerRepository,
)
from modules.debts.infrastructure.security.hmac_cpf_fingerprinter import (
    HMACCPFFingerprinter,
    initialize_key,
)
from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.entities import Tenant
from modules.tenancy.infrastructure.repositories.django_tenant_repository import (
    DjangoTenantRepository,
)

CPF_DIGITS = "00000000191"


@pytest.fixture
def world():
    a, b = [
        DjangoTenantRepository().create(Tenant.create(name, uuid4().hex))
        for name in ("Alfa", "Beta")
    ]
    users = {}
    for label, tenant, role in [
        ("ma", a, "MANAGER"),
        ("oa", a, "OPERATOR"),
        ("mb", b, "MANAGER"),
        ("external", None, None),
        ("super", None, None),
        ("inactive", a, "MANAGER"),
        ("disabled", a, "MANAGER"),
    ]:
        user = User.objects.create_user(
            uuid4().hex,
            password="synthetic-password",
            is_active=label != "inactive",
            is_superuser=label == "super",
            is_staff=label == "super",
        )
        users[label] = user
        if tenant:
            Membership.objects.create(
                user=user,
                tenant_id=tenant.id,
                role=role,
                status="INACTIVE" if label == "disabled" else "ACTIVE",
            )
    initialize_key()
    return a, b, users


@pytest.fixture
def client_for():
    def client(user=None, csrf=True):
        result = APIClient(enforce_csrf_checks=True)
        if user:
            result.force_login(user)
        if csrf:
            token = result.get("/api/v1/auth/csrf/").json()["csrf_token"]
            result.credentials(HTTP_X_CSRFTOKEN=token)
        return result

    return client


def create(tenant, actor=None, name="Consumidor Exemplo", cpf=CPF_DIGITS):
    return CreateCustomer(DjangoCustomerRepository(), HMACCPFFingerprinter()).execute(
        TenantContext(tenant.id, actor.pk if actor else None), name, cpf
    )


def url(tenant, row=None):
    return f"/api/v1/tenants/{tenant.id}/customers/" + (f"{row.id}/" if row else "")


@pytest.fixture
def imports(world, client_for):
    from unittest.mock import patch

    from .portfolio_helpers import create as portfolio
    from .portfolio_helpers import creditor

    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent, users["ma"])
    with patch("modules.debts.interfaces.api.import_views.RedisImportRateLimiter.consume_import"):
        yield a, b, users, grouping, client_for(users["ma"])
