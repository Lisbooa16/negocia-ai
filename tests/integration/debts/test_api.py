from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Customer
from modules.identity.infrastructure.django.models import Membership, User
from modules.tenancy.infrastructure.django.models import Tenant

from .conftest import CPF_DIGITS, create, url

pytestmark = pytest.mark.django_db


def test_customer_flow_isolation_noop_and_private_responses(world, client_for):
    a, b, users = world
    client = client_for(users["ma"])
    user_count, membership_count = User.objects.count(), Membership.objects.count()
    response = client.post(
        url(a), {"full_name": "  Consumidor Exemplo Á  ", "cpf": CPF_DIGITS}, format="json"
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert set(data) == {"id", "full_name", "created_at", "updated_at"}
    assert data["full_name"] == "Consumidor Exemplo Á"
    assert User.objects.count() == user_count and Membership.objects.count() == membership_count
    event = AuditEvent.objects.get(action="customer.create", outcome="SUCCESS")
    assert str(event.correlation_id) == response["X-Correlation-ID"]
    assert event.target_type == "CUSTOMER" and str(event.target_id) == data["id"]
    row = Customer.objects.get(pk=data["id"])
    for private_response in [response, client.get(url(a)), client.get(url(a, row))]:
        assert {"no-store", "private"} <= set(private_response["Cache-Control"].split(", "))
        assert CPF_DIGITS not in private_response.content.decode()
        assert row.cpf_fingerprint not in private_response.content.decode()
    assert client.patch(url(a, row), {"full_name": data["full_name"]}, format="json").json() == data
    assert not AuditEvent.objects.filter(action="customer.update").exists()
    response = client.patch(url(a, row), {"full_name": "Outro Nome"}, format="json")
    assert response.status_code == 200
    assert response.json()["created_at"] == data["created_at"]
    assert AuditEvent.objects.filter(action="customer.update", outcome="SUCCESS").count() == 1
    foreign = create(b, users["mb"])
    missing = SimpleNamespace(id=uuid4())
    for method in (
        client.get,
        lambda path: client.patch(path, {"full_name": "Proibido"}, format="json"),
    ):
        external, absent = method(url(a, foreign)), method(url(a, missing))
        assert external.status_code == absent.status_code == 404
        assert external.json() == absent.json()
    assert Customer.objects.get(pk=foreign.id).full_name == foreign.full_name
    assert client.get(url(a)).json()["count"] == 1


@pytest.mark.parametrize("label", ["oa", "external", "super", "inactive", "disabled", None])
def test_write_authorization(world, client_for, label):
    a, _, users = world
    row = create(a)
    client = client_for(users[label] if label else None)
    for response in [
        client.post(url(a), {"full_name": "Nome", "cpf": CPF_DIGITS}, format="json"),
        client.patch(url(a, row), {"full_name": "Proibido"}, format="json"),
    ]:
        assert response.status_code == 403
        assert {"no-store", "private"} <= set(response["Cache-Control"].split(", "))
    assert Customer.objects.count() == 1
    assert Customer.objects.get(pk=row.id).full_name == row.full_name


@pytest.mark.parametrize(
    "label,status",
    [
        ("ma", 200),
        ("oa", 200),
        ("external", 403),
        ("super", 403),
        ("inactive", 403),
        ("disabled", 403),
        (None, 403),
    ],
)
def test_read_authorization(world, client_for, label, status):
    a, _, users = world
    row = create(a)
    client = client_for(users[label] if label else None)
    assert client.get(url(a)).status_code == status
    assert client.get(url(a, row)).status_code == status


@pytest.mark.parametrize(
    "payload",
    [
        {"full_name": "Nome", "cpf": 191},
        {"full_name": "Nome", "cpf": True},
        {"full_name": "Nome", "cpf": "00000000192"},
        {"full_name": "\nNome", "cpf": CPF_DIGITS},
        {"full_name": " ", "cpf": CPF_DIGITS},
        {"full_name": 123, "cpf": CPF_DIGITS},
        *[
            {"full_name": "Nome", "cpf": CPF_DIGITS, field: "forbidden"}
            for field in (
                "id",
                "tenant_id",
                "cpf_fingerprint",
                "cpf_key_version",
                "created_at",
                "updated_at",
            )
        ],
    ],
)
def test_invalid_create_never_persists(world, client_for, payload):
    a, _, users = world
    response = client_for(users["ma"]).post(url(a), payload, format="json")
    assert response.status_code == 400
    assert not Customer.objects.exists()
    assert not AuditEvent.objects.filter(action="customer.create", outcome="SUCCESS").exists()
    assert CPF_DIGITS not in response.content.decode()


@pytest.mark.parametrize(
    "field",
    [
        "cpf",
        "tenant_id",
        "id",
        "cpf_fingerprint",
        "cpf_key_version",
        "created_at",
        "updated_at",
        "status",
    ],
)
def test_patch_forbidden_fields(world, client_for, field):
    a, _, users = world
    row = create(a)
    response = client_for(users["ma"]).patch(
        url(a, row), {"full_name": "Proibido", field: "forbidden"}, format="json"
    )
    assert response.status_code == 400
    assert Customer.objects.get(pk=row.id).full_name == row.full_name


def test_duplicate_is_sanitized_and_tenant_scoped(world, client_for, caplog):
    a, b, users = world
    row = create(a)
    response = client_for(users["ma"]).post(
        url(a), {"full_name": "Outro", "cpf": "000.000.001-91"}, format="json"
    )
    assert response.status_code == 409
    denied = AuditEvent.objects.get(action="customer.create", outcome="DENIED")
    assert denied.tenant_id == a.id and denied.target_id is None
    assert denied.reason_code == "DUPLICATE_RESOURCE"
    other = create(b)
    assert other.cpf_fingerprint != row.cpf_fingerprint
    assert Customer.objects.count() == 2
    assert row.full_name not in caplog.text and CPF_DIGITS not in caplog.text
    assert row.cpf_fingerprint not in caplog.text
    for event in AuditEvent.objects.all():
        assert CPF_DIGITS not in str(event.metadata) and row.full_name not in str(event.metadata)


@pytest.mark.parametrize(
    "query", ["offset=-1", "limit=0", "limit=101", "cpf=00000000191", "full_name=X", "tenant_id=X"]
)
def test_reject_unknown_filters_and_bad_pages(world, client_for, query):
    a, _, users = world
    assert client_for(users["oa"]).get(url(a) + "?" + query).status_code == 400


def test_sql_pagination_and_operator_reads(world, client_for):
    a, _, users = world
    first = create(a)
    second = create(a, cpf="00000000272")
    client = client_for(users["oa"])
    with CaptureQueriesContext(connection) as queries:
        response = client.get(url(a) + "?offset=1&limit=1")
    assert response.json()["count"] == 2
    assert response.json()["results"][0]["id"] == str(second.id)
    assert first.id != second.id
    assert any("LIMIT 1 OFFSET 1" in item["sql"] for item in queries)


@pytest.mark.parametrize("method", ["post", "patch"])
def test_csrf_enforced(world, client_for, method):
    a, _, users = world
    row = create(a)
    client = client_for(users["ma"], csrf=False)
    response = getattr(client, method)(
        url(a, row) if method == "patch" else url(a),
        {"full_name": "Proibido", "cpf": CPF_DIGITS}
        if method == "post"
        else {"full_name": "Proibido"},
        format="json",
    )
    assert response.status_code == 403
    assert Customer.objects.count() == 1
    assert Customer.objects.get(pk=row.id).full_name == row.full_name


def test_suspension_and_revocation_take_effect_next_request(world, client_for):
    a, _, users = world
    client = client_for(users["ma"])
    assert client.get(url(a)).status_code == 200
    Membership.objects.filter(user=users["ma"]).update(role="OPERATOR")
    assert (
        client.post(url(a), {"full_name": "Nome", "cpf": CPF_DIGITS}, format="json").status_code
        == 403
    )
    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    assert client.get(url(a)).status_code == 403
    assert not Customer.objects.exists()


@pytest.mark.parametrize("operation", ["create", "update"])
def test_audit_failure_rolls_back_mutation(world, client_for, monkeypatch, operation):
    a, _, users = world
    row = create(a) if operation == "update" else None

    def unavailable(*args, **kwargs):
        raise AuditUnavailableError("unavailable")

    monkeypatch.setattr(
        "modules.audit.infrastructure.service.DjangoAuditWriter.append", unavailable
    )
    client = client_for(users["ma"])
    response = (
        client.patch(url(a, row), {"full_name": "Proibido"}, format="json")
        if row
        else client.post(url(a), {"full_name": "Nome", "cpf": CPF_DIGITS}, format="json")
    )
    assert response.status_code == 503
    if row:
        assert Customer.objects.get(pk=row.id).full_name == row.full_name
    else:
        assert not Customer.objects.exists()


def test_external_tenant_denial_is_global(world, client_for):
    _a, b, users = world
    response = client_for(users["ma"]).post(
        url(b), {"full_name": "Nome", "cpf": CPF_DIGITS}, format="json"
    )
    assert response.status_code == 403
    event = AuditEvent.objects.get(action="access.denied")
    assert event.tenant_id is None and event.target_id is None
    assert not Customer.objects.exists()
