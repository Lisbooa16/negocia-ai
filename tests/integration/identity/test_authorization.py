from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "name,allowed",
    [
        ("ma", True),
        ("oa", True),
        ("dual", True),
        ("none", False),
        ("disabled", False),
        ("super", False),
        ("mb", False),
    ],
)
def test_read_matrix(world, login_client, name, allowed):
    a, _, users, rows = world
    client = login_client(users[name])
    base = f"/api/v1/tenants/{a.id}/creditors/"
    assert client.get(base).status_code == (200 if allowed else 403)
    assert client.get(f"{base}{rows['a'][0].id}/").status_code == (200 if allowed else 403)
    if allowed:
        response = client.get(base).json()
        assert [r["id"] for r in response["results"]] == [str(r.id) for r in rows["a"]]


@pytest.mark.parametrize(
    "name,expected",
    [
        ("ma", 201),
        ("oa", 403),
        ("dual", 201),
        ("none", 403),
        ("disabled", 403),
        ("super", 403),
        ("mb", 403),
    ],
)
def test_create_matrix(world, login_client, name, expected):
    a, _, users, _ = world
    client = login_client(users[name])
    response = client.post(
        f"/api/v1/tenants/{a.id}/creditors/",
        {"external_reference": " NEW-BANK ", "legal_name": " Bank "},
        format="json",
        HTTP_X_ROLE="MANAGER",
    )
    assert response.status_code == expected
    assert Creditor.objects.filter(tenant_id=a.id, external_reference="new-bank").exists() is (
        expected == 201
    )


@pytest.mark.parametrize(
    "name,expected",
    [
        ("ma", 200),
        ("oa", 403),
        ("dual", 200),
        ("none", 403),
        ("disabled", 403),
        ("super", 403),
        ("mb", 403),
    ],
)
def test_update_matrix(world, login_client, name, expected):
    a, _, users, rows = world
    client = login_client(users[name])
    original = rows["a"][0]
    response = client.patch(
        f"/api/v1/tenants/{a.id}/creditors/{original.id}/",
        {"legal_name": "Changed", "display_name": "New", "status": "INACTIVE"},
        format="json",
    )
    assert response.status_code == expected
    row = Creditor.objects.get(pk=original.id)
    assert row.legal_name == ("Changed" if expected == 200 else original.legal_name)
    assert row.external_reference == original.external_reference
    assert row.tenant_id == original.tenant_id


@pytest.mark.parametrize("method", ["get", "patch"])
def test_cross_tenant_equals_missing(world, login_client, method):
    a, _, users, rows = world
    client = login_client(users["ma"])
    responses = [
        getattr(client, method)(
            f"/api/v1/tenants/{a.id}/creditors/{pk}/",
            **({"data": {"legal_name": "Forged"}, "format": "json"} if method == "patch" else {}),
        )
        for pk in (rows["b"][0].id, uuid4())
    ]
    assert [r.status_code for r in responses] == [404, 404]
    assert responses[0].json() == responses[1].json()
    assert Creditor.objects.get(pk=rows["b"][0].id).legal_name == rows["b"][0].legal_name


def test_denied_tenants_equivalent_and_no_creditor_query(world, login_client):
    a, b, users, _ = world
    client = login_client(users["ma"])
    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    responses = []
    for tenant_id in (a.id, b.id, uuid4(), "invalid"):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(f"/api/v1/tenants/{tenant_id}/creditors/")
        assert response.status_code == 403
        assert not any('"tenancy_creditor"' in q["sql"] for q in queries)
        responses.append(response.json())
    assert all(r == responses[0] for r in responses)


@pytest.mark.parametrize("change", ["membership", "role", "tenant", "user"])
def test_revocation_next_request(world, login_client, change):
    a, b, users, _ = world
    client = login_client(users["dual"])
    base = f"/api/v1/tenants/{a.id}/creditors/"
    assert client.get(base).status_code == 200
    if change == "membership":
        Membership.objects.filter(user=users["dual"], tenant_id=a.id).update(status="INACTIVE")
    elif change == "role":
        Membership.objects.filter(user=users["dual"], tenant_id=a.id).update(role="OPERATOR")
    elif change == "tenant":
        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    else:
        User.objects.filter(pk=users["dual"].pk).update(is_active=False)
    response = client.post(
        base, {"external_reference": "denied", "legal_name": "Bank"}, format="json"
    )
    assert response.status_code == 403
    assert not Creditor.objects.filter(external_reference="denied").exists()
    assert client.get(f"/api/v1/tenants/{b.id}/creditors/").status_code == (
        403 if change == "user" else 200
    )


@pytest.mark.parametrize(
    "method,field",
    [
        (method, field)
        for method in ("post", "patch")
        for field in (
            "tenant_id",
            "id",
            "created_at",
            "updated_at",
            "role",
            "unknown",
            "external_reference",
        )
        if (method, field) != ("post", "external_reference")
    ],
)
def test_forbidden_fields(world, login_client, method, field):
    a, _, users, rows = world
    client = login_client(users["ma"])
    base = f"/api/v1/tenants/{a.id}/creditors/"
    payload = (
        {"external_reference": "new", "legal_name": "Bank"}
        if method == "post"
        else {"legal_name": "Changed"}
    )
    payload[field] = "forged"
    response = getattr(client, method)(
        base if method == "post" else f"{base}{rows['a'][0].id}/", payload, format="json"
    )
    assert response.status_code == 400
    assert Creditor.objects.count() == 4
    assert Creditor.objects.get(pk=rows["a"][0].id).legal_name == rows["a"][0].legal_name


@pytest.mark.parametrize("method", ["post", "patch"])
def test_business_csrf(world, login_client, method):
    a, _, users, rows = world
    client = login_client(users["ma"])
    client.credentials()
    base = f"/api/v1/tenants/{a.id}/creditors/"
    response = getattr(client, method)(
        base if method == "post" else f"{base}{rows['a'][0].id}/",
        {"legal_name": "Forged"},
        format="json",
    )
    assert response.status_code == 403
    assert Creditor.objects.count() == 4


def test_duplicate_pagination_filter_and_atomic_update(world, login_client):
    a, _, users, rows = world
    client = login_client(users["ma"])
    base = f"/api/v1/tenants/{a.id}/creditors/"
    assert (
        client.post(
            base, {"external_reference": "bank-0", "legal_name": "Other"}, format="json"
        ).status_code
        == 409
    )
    response = client.get(base, {"limit": 1, "offset": 1}).json()
    assert response["count"] == 2 and len(response["results"]) == 1
    assert response["results"][0]["id"] == str(rows["a"][1].id)
    for query in ({"limit": 101}, {"offset": -1}, {"status": "unknown"}):
        assert client.get(base, query).status_code == 400
    detail = f"{base}{rows['a'][0].id}/"
    before = client.get(detail).json()
    assert (
        client.patch(
            detail, {"legal_name": "Valid", "status": "invalid"}, format="json"
        ).status_code
        == 400
    )
    assert client.get(detail).json() == before
    assert client.patch(detail, {"legal_name": " Bank 0 "}, format="json").json() == before
    assert client.patch(detail, {"status": "INACTIVE"}, format="json").status_code == 200
    assert len(client.get(base, {"status": "INACTIVE"}).json()["results"]) == 1
    assert client.delete(detail).status_code == 405


def test_unauthenticated_business(world):
    a = world[0]
    client = APIClient(enforce_csrf_checks=True)
    assert client.get(f"/api/v1/tenants/{a.id}/creditors/").status_code == 403


def test_role_denial_does_not_query_business_resources(world, login_client):
    a, _, users, _ = world
    client = login_client(users["oa"])
    with CaptureQueriesContext(connection) as queries:
        response = client.post(
            f"/api/v1/tenants/{a.id}/creditors/",
            {"external_reference": "denied", "legal_name": "Bank"},
            format="json",
        )
    assert response.status_code == 403
    assert not any('"tenancy_creditor"' in q["sql"] for q in queries)
    assert not any("FOR UPDATE" in q["sql"] for q in queries)


@pytest.mark.parametrize(
    "case", ["missing_membership", "inactive_membership", "suspended_tenant", "missing_tenant"]
)
def test_unauthorized_write_does_not_acquire_row_locks(world, login_client, case):
    a, b, users, _ = world
    client = login_client(users["disabled" if case == "inactive_membership" else "ma"])
    selected = a.id
    if case == "missing_membership":
        selected = b.id
    elif case == "suspended_tenant":
        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    elif case == "missing_tenant":
        selected = uuid4()
    with CaptureQueriesContext(connection) as queries:
        response = client.post(
            f"/api/v1/tenants/{selected}/creditors/",
            {"external_reference": "denied", "legal_name": "Bank"},
            format="json",
        )
    assert response.status_code == 403
    assert response.json() == {"code": "permission_denied", "detail": "Permission denied."}
    assert not any("FOR UPDATE" in q["sql"] for q in queries)
    assert Creditor.objects.count() == 4


def test_arbitrary_initial_status_is_rejected(world, login_client):
    a, _, users, _ = world
    client = login_client(users["ma"])
    response = client.post(
        f"/api/v1/tenants/{a.id}/creditors/",
        {"external_reference": "new", "legal_name": "Bank", "status": "INACTIVE"},
        format="json",
    )
    assert response.status_code == 400
    assert Creditor.objects.count() == 4


@pytest.mark.parametrize("method", ["post", "patch"])
def test_malformed_tenant_write_is_denied_before_business_query(world, login_client, method):
    client = login_client(world[2]["ma"])
    url = "/api/v1/tenants/malformed/creditors/"
    if method == "patch":
        url += f"{world[3]['a'][0].id}/"
    with CaptureQueriesContext(connection) as queries:
        response = getattr(client, method)(url, {"legal_name": "Forged"}, format="json")
    assert response.status_code == 403
    assert response.json() == {"code": "permission_denied", "detail": "Permission denied."}
    assert not any('"tenancy_creditor"' in q["sql"] for q in queries)


@pytest.mark.parametrize("method", ["get", "patch"])
def test_malformed_creditor_identifier_is_not_found(world, login_client, method):
    a, _, users, _ = world
    client = login_client(users["ma"])
    url = f"/api/v1/tenants/{a.id}/creditors/malformed/"
    response = getattr(client, method)(
        url, **({"data": {"legal_name": "Forged"}, "format": "json"} if method == "patch" else {})
    )
    assert response.status_code == 404
    assert response.json() == {"code": "not_found", "detail": "Creditor not found."}
    assert Creditor.objects.count() == 4
