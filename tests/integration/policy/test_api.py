from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.infrastructure.django.models import Membership
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.tenancy.infrastructure.django.models import Creditor, Tenant

from .helpers import create, creditor, payload, portfolio, url

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("specific", [False, True])
def test_create_read_audit_and_immutable_endpoints(world, client_for, specific, caplog):
    a, _, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent) if specific else None
    client = client_for(users["ma"])
    data = payload(parent, grouping)
    data.update(external_reference=" TECH-REF ", name=" Nome Á ")
    response = client.post(url(a), data, format="json")
    assert response.status_code == 201, response.content
    result = response.json()
    assert result["external_reference"] == "tech-ref" and result["name"] == "Nome Á"
    assert result["enabled"] and result["portfolio_id"] == (str(grouping.id) if grouping else None)
    version = result["latest_version"]
    assert (
        version["version"] == 1 and version["status"] == "DRAFT" and version["published_at"] is None
    )
    assert version["terms"]["discount_initial_pct"] == "10.00"
    assert version["criteria"] == dict(
        min_overdue_days=None,
        max_overdue_days=None,
        min_outstanding_amount=None,
        max_outstanding_amount=None,
    )
    assert "created_by" not in version and "tenant_id" not in result
    row = NegotiationPolicy.objects.get(pk=result["id"])
    assert NegotiationPolicyVersion.objects.get(policy=row).created_by_id == users["ma"].pk
    event = AuditEvent.objects.get(action="policy.create", outcome="SUCCESS")
    assert event.target_type == "POLICY" and event.target_id == row.id
    assert event.actor_id == users["ma"].pk and event.tenant_id == a.id
    assert str(event.correlation_id) == response["X-Correlation-ID"]
    assert event.metadata == {"source": "INTERNAL"}
    assert "tech-ref" not in caplog.text and "Nome Á" not in caplog.text
    for reply in (response, client.get(url(a)), client.get(url(a, row))):
        assert {"no-store", "private"} <= set(reply["Cache-Control"].split(", "))
        assert reply["X-Correlation-ID"]
    assert client.get(url(a, row)).json() == result
    for method in (client.patch, client.delete, client.put):
        assert method(url(a, row), {}, format="json").status_code == 405
    assert NegotiationPolicyVersion.objects.count() == 1


@pytest.mark.parametrize(
    "label,read,write",
    [
        ("ma", 200, 201),
        ("oa", 200, 403),
        ("mb", 403, 403),
        ("super", 403, 403),
        ("external", 403, 403),
        ("disabled", 403, 403),
        ("inactive", 403, 403),
        (None, 403, 403),
    ],
)
def test_rbac(world, client_for, label, read, write):
    a, _, users = world
    parent = creditor(a)
    result = create(a, users["ma"], parent)
    client = client_for(users.get(label))
    assert client.get(url(a)).status_code == read
    assert client.get(url(a, result.policy)).status_code == read
    assert client.post(url(a), payload(parent), format="json").status_code == write
    assert NegotiationPolicy.objects.count() == (2 if write == 201 else 1)


def test_csrf_suspension_and_consumer_cookie(world, client_for):
    a, _, users = world
    parent = creditor(a)
    client = client_for(users["ma"], csrf=False)
    assert client.post(url(a), payload(parent), format="json").status_code == 403
    consumer = client_for()
    consumer.cookies["negocia_consumer_session"] = uuid4().hex
    assert consumer.get(url(a)).status_code == 403
    assert consumer.post(url(a), payload(parent), format="json").status_code == 403
    Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    client = client_for(users["ma"])
    assert client.get(url(a)).status_code == 403
    assert client.post(url(a), payload(parent), format="json").status_code == 403
    assert not NegotiationPolicy.objects.exists() and not NegotiationPolicyVersion.objects.exists()


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("external_creditor", 404),
        ("missing_creditor", 404),
        ("external_portfolio", 404),
        ("missing_portfolio", 404),
        ("wrong_creditor", 409),
        ("inactive_creditor", 409),
        ("inactive_portfolio", 409),
    ],
)
def test_parent_chain(world, client_for, mode, expected):
    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    data = payload(parent, grouping)
    if mode == "external_creditor":
        data["creditor_id"] = str(creditor(b).id)
    if mode == "missing_creditor":
        data["creditor_id"] = str(uuid4())
    if mode == "external_portfolio":
        data["portfolio_id"] = str(portfolio(b).id)
    if mode == "missing_portfolio":
        data["portfolio_id"] = str(uuid4())
    if mode == "wrong_creditor":
        data["portfolio_id"] = str(portfolio(a, creditor(a)).id)
    if mode == "inactive_creditor":
        Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")
    if mode == "inactive_portfolio":
        Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")
    response = client_for(users["ma"]).post(url(a), data, format="json")
    assert response.status_code == expected, response.content
    assert not NegotiationPolicy.objects.exists() and not NegotiationPolicyVersion.objects.exists()
    assert not AuditEvent.objects.filter(action="policy.create", outcome="SUCCESS").exists()


def test_duplicates_historical_reads_and_idor(world, client_for):
    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    client = client_for(users["ma"])
    data = payload(parent, grouping)
    assert client.post(url(a), data, format="json").status_code == 201
    assert client.post(url(a), data, format="json").status_code == 409
    data["creditor_id"] = str(creditor(a).id)
    data["portfolio_id"] = None
    assert client.post(url(a), data, format="json").status_code == 201
    foreign = create(b, users["mb"], creditor(b)).policy
    assert (
        client.get(url(a, foreign)).json() == client.get(url(a, SimpleNamespace(id=uuid4()))).json()
    )
    assert client.get(url(a, SimpleNamespace(id="invalid"))).status_code == 404
    Creditor.objects.filter(pk=parent.id).update(status="INACTIVE")
    Portfolio.objects.filter(pk=grouping.id).update(status="INACTIVE")
    assert client.get(url(a)).json()["count"] == 2
    assert (
        AuditEvent.objects.filter(
            action="policy.create", outcome="DENIED", reason_code="DUPLICATE_RESOURCE"
        ).count()
        == 1
    )


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "id",
        "version",
        "status",
        "enabled",
        "created_by",
        "published_at",
        "created_at",
        "updated_at",
        "policy_id",
        "latest_version",
    ],
)
def test_reject_server_fields(world, client_for, field):
    a, _, users = world
    data = payload(creditor(a))
    data[field] = None
    assert client_for(users["ma"]).post(url(a), data, format="json").status_code == 400
    assert not NegotiationPolicy.objects.exists()


@pytest.mark.parametrize(
    "path,value",
    [
        ("terms.extra", None),
        ("criteria.extra", 0),
        ("terms.discount_initial_pct", 10),
        ("terms.discount_initial_pct", 10.0),
        ("terms.discount_initial_pct", True),
        ("terms.discount_initial_pct", "1e1"),
        ("terms.discount_initial_pct", "NaN"),
        ("terms.discount_initial_pct", "sNaN"),
        ("terms.discount_initial_pct", "Infinity"),
        ("terms.discount_initial_pct", "100.00"),
        ("terms.discount_initial_pct", "10.001"),
        ("terms.discount_min_pct", "11.00"),
        ("terms.min_installment_amount", "0"),
        ("terms.min_installment_amount", "10000000000000000.00"),
        ("terms.max_installments", True),
        ("terms.max_installments", 2.0),
        ("terms.max_installments", "2"),
        ("terms.max_installments", 25),
        ("terms.max_installments", 1),
        ("terms.currency", "USD"),
        ("terms.first_payment_max_days", 366),
        ("terms.offer_expiry_hours", 169),
        ("criteria.min_overdue_days", -1),
        ("criteria.max_overdue_days", 2**31),
        ("criteria.min_overdue_days", False),
        ("criteria.min_outstanding_amount", "0"),
        ("priority", True),
        ("priority", 1.0),
        ("priority", "1"),
        ("priority", 1001),
        ("effective_from", "2026-12-10T10:00:00"),
        ("name", "bad\nname"),
    ],
)
def test_invalid_payloads(world, client_for, path, value):
    a, _, users = world
    data = payload(creditor(a))
    if "." in path:
        parent, field = path.split(".")
        data[parent][field] = value
    else:
        data[path] = value
    response = client_for(users["ma"]).post(url(a), data, format="json")
    assert response.status_code == 400, response.content
    assert not NegotiationPolicy.objects.exists() and not NegotiationPolicyVersion.objects.exists()
    assert AuditEvent.objects.filter(action="policy.create", outcome="DENIED").exists()


def test_dates_criteria_and_explicit_priority(world, client_for):
    a, _, users = world
    client = client_for(users["ma"])
    data = payload(creditor(a))
    data["effective_from"] = "2026-12-10T10:00:00-03:00"
    data["effective_until"] = "2026-12-10T13:00:00Z"
    assert client.post(url(a), data, format="json").status_code == 400
    data["effective_until"] = "2026-12-11T13:00:00Z"
    data["criteria"] = {"min_overdue_days": 10, "max_overdue_days": 9}
    assert client.post(url(a), data, format="json").status_code == 400
    data["criteria"] = {"min_outstanding_amount": "2.00", "max_outstanding_amount": "1.00"}
    assert client.post(url(a), data, format="json").status_code == 400
    data["criteria"] = {"min_outstanding_amount": "1.00", "max_outstanding_amount": "1.00"}
    priority = data.pop("priority")
    assert client.post(url(a), data, format="json").status_code == 400
    data["priority"] = priority
    response = client.post(url(a), data, format="json")
    assert response.status_code == 201, response.content
    assert response.json()["latest_version"]["effective_from"] == "2026-12-10T13:00:00Z"


@pytest.mark.parametrize(
    "query",
    [
        "?unknown=1",
        "?enabled=1",
        "?enabled=yes",
        "?offset=-1",
        "?limit=101",
        "?limit=1.0",
        "?creditor_id=bad",
        "?portfolio_id=null",
        "?limit=1&limit=2",
    ],
)
def test_invalid_filters(world, client_for, query):
    a, _, users = world
    assert client_for(users["oa"]).get(url(a) + query).status_code == 400


def test_sql_pagination_filters_latest_revision_no_n_plus_one(world, client_for):
    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent)
    for i in range(5):
        create(a, users["ma"], parent, grouping, str(i))
    row = NegotiationPolicy.objects.first()
    latest = NegotiationPolicyVersion.objects.get(policy=row)
    latest.id = uuid4()
    latest.version = 2
    latest.save(force_insert=True)
    client = client_for(users["oa"])
    with CaptureQueriesContext(connection) as queries:
        response = client.get(url(a) + "?offset=1&limit=2&enabled=true")
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 5 and len(response.json()["results"]) == 2
    policy_queries = [q["sql"] for q in queries if 'FROM "policy_' in q["sql"]]
    assert len(policy_queries) == 3
    assert any("LIMIT 2 OFFSET 1" in sql for sql in policy_queries)
    assert client.get(url(a, row)).json()["latest_version"]["version"] == 2
    for field, value in [
        ("creditor_id", creditor(b).id),
        ("portfolio_id", portfolio(b).id),
        ("creditor_id", uuid4()),
        ("portfolio_id", uuid4()),
        ("enabled", "false"),
    ]:
        assert client.get(url(a) + f"?{field}={value}").json()["count"] == 0
    assert (
        client.get(url(a) + f"?portfolio_id={grouping.id}&creditor_id={parent.id}").json()["count"]
        == 5
    )


@pytest.mark.parametrize("failure", ["policy", "version", "audit", "integrity"])
def test_atomic_failure_and_retry(world, client_for, monkeypatch, failure):
    a, _, users = world
    parent = creditor(a)
    data = payload(parent)
    client = client_for(users["ma"])
    target, method = (
        (NegotiationPolicy.objects, "create")
        if failure in ("policy", "integrity")
        else (
            (NegotiationPolicyVersion.objects, "create")
            if failure == "version"
            else (
                __import__(
                    "modules.audit.infrastructure.repositories.events",
                    fromlist=["DjangoAuditWriter"],
                ).DjangoAuditWriter,
                "append",
            )
        )
    )
    original = getattr(target, method)

    def fail(*args, **kwargs):
        if failure == "integrity":
            raise IntegrityError("unexpected integrity failure")
        raise AuditUnavailableError("storage unavailable")

    monkeypatch.setattr(target, method, fail)
    response = client.post(url(a), data, format="json")
    assert response.status_code == 503, response.content
    assert not NegotiationPolicy.objects.exists() and not NegotiationPolicyVersion.objects.exists()
    assert not AuditEvent.objects.filter(action="policy.create", outcome="SUCCESS").exists()
    monkeypatch.setattr(target, method, original)
    assert client.post(url(a), data, format="json").status_code == 201


def test_outer_rollback_and_direct_repository_authorization(world):
    a, _, users = world
    parent = creditor(a)
    with pytest.raises(RuntimeError), transaction.atomic():
        create(a, users["ma"], parent)
        raise RuntimeError("rollback")
    assert not NegotiationPolicy.objects.exists() and not NegotiationPolicyVersion.objects.exists()
    assert not AuditEvent.objects.filter(action="policy.create", outcome="SUCCESS").exists()
    create(a, users["ma"], parent)
    Membership.objects.filter(user=users["ma"]).update(role="OPERATOR")
    from modules.identity.domain.exceptions import AccessDeniedError

    with pytest.raises(AccessDeniedError):
        create(a, users["ma"], parent, reference="new")
    assert NegotiationPolicy.objects.count() == 1


def test_history_missing_is_sanitized(world, client_for):
    a, _, users = world
    result = create(a, users["ma"], creditor(a))
    NegotiationPolicyVersion.objects.filter(policy_id=result.policy.id).delete()
    response = client_for(users["ma"]).get(url(a, result.policy))
    assert response.status_code == 503 and response.json()["code"] == "policy_state_unavailable"
