from dataclasses import asdict
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.debts.infrastructure.django.models import Portfolio
from modules.identity.infrastructure.django.models import Membership
from modules.policy.application.version_commands import CreateVersionCommand, VersionFilters
from modules.policy.domain.exceptions import PolicyStateUnavailableError
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.infrastructure.django.models import NegotiationPolicy, NegotiationPolicyVersion
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.infrastructure.django.models import Creditor, Tenant
from tests.unit.policy.helpers import terms

from .helpers import create, creditor, payload, portfolio, url

pytestmark = pytest.mark.django_db


def setup(world, client_for, specific=False):
    a, b, users = world
    parent = creditor(a)
    grouping = portfolio(a, parent) if specific else None
    result = create(a, users["ma"], parent, grouping)
    return SimpleNamespace(
        a=a,
        b=b,
        users=users,
        parent=parent,
        grouping=grouping,
        result=result,
        client=client_for(users["ma"]),
        context=TenantContext(a.id, users["ma"].pk),
        base=url(a, result.policy),
        versions=url(a, result.policy) + "versions/",
        repo=DjangoPolicyRepository(),
    )


def version_payload(parent, expected=1):
    data = payload(parent)
    return {key: data[key] for key in ("terms", "criteria", "priority")} | {
        "expected_latest_version": expected
    }


def publish_url(s, version=None):
    return s.versions + str(version or s.result.latest_version.id) + "/publish/"


def test_full_lifecycle_audit_idempotence_and_temporal_lookup(world, client_for):
    s = setup(world, client_for)
    first = NegotiationPolicyVersion.objects.get(pk=s.result.latest_version.id)
    original = asdict(s.result.latest_version)
    response = s.client.post(publish_url(s), {}, format="json")
    assert response.status_code == 200, response.content
    one = response.json()
    assert (
        not one["replayed"] and one["version"]["published_at"] == one["version"]["effective_from"]
    )
    event = AuditEvent.objects.get(action="policy.version.publish", outcome="SUCCESS")
    assert event.target_type == "POLICY_VERSION" and event.target_id == first.id
    assert event.actor_id == s.users["ma"].pk and event.tenant_id == s.a.id
    assert str(event.correlation_id) == response["X-Correlation-ID"]
    assert event.metadata == {"source": "INTERNAL"}
    original_row = NegotiationPolicyVersion.objects.values().get(pk=first.id)
    response = s.client.post(s.versions, version_payload(s.parent), format="json")
    assert response.status_code == 201, response.content
    v2 = response.json()
    assert v2["version"] == 2 and v2["status"] == "DRAFT" and v2["published_at"] is None
    assert v2["criteria"]["min_overdue_days"] is None and "created_by" not in v2
    assert NegotiationPolicyVersion.objects.values().get(pk=first.id) == original_row
    assert (
        s.repo.get_effective_version(s.context, s.result.policy.id, timezone.now()).id == first.id
    )
    assert s.client.get(s.base).json()["latest_version"]["id"] == v2["id"]
    second = s.client.post(publish_url(s, v2["id"]), {}, format="json")
    assert second.status_code == 200 and not second.json()["replayed"]
    root = NegotiationPolicy.objects.get(pk=s.result.policy.id)
    events = AuditEvent.objects.filter(outcome="SUCCESS").count()
    for identity in (first.id, v2["id"]):
        replay = s.client.post(publish_url(s, identity), {}, format="json")
        assert replay.status_code == 200 and replay.json()["replayed"]
        assert {"no-store", "private"} <= set(replay["Cache-Control"].split(", "))
        assert replay["X-Correlation-ID"]
    assert NegotiationPolicy.objects.get(pk=root.id).updated_at == root.updated_at
    assert AuditEvent.objects.filter(outcome="SUCCESS").count() == events
    assert first.created_by_id == original["created_by"]
    assert s.repo.get_effective_version(s.context, root.id, timezone.now()).version == 2
    creation = AuditEvent.objects.get(action="policy.version.create", outcome="SUCCESS")
    assert creation.target_type == "POLICY_VERSION" and str(creation.target_id) == v2["id"]


@pytest.mark.parametrize(
    "label,read,write",
    [
        ("ma", 200, 200),
        ("oa", 200, 403),
        ("mb", 403, 403),
        ("super", 403, 403),
        ("external", 403, 403),
        ("disabled", 403, 403),
        ("inactive", 403, 403),
        (None, 403, 403),
    ],
)
def test_version_rbac(world, client_for, label, read, write):
    s = setup(world, client_for)
    client = client_for(s.users.get(label))
    assert client.get(s.versions).status_code == read
    assert client.get(s.versions + str(s.result.latest_version.id) + "/").status_code == read
    assert client.post(publish_url(s), {}, format="json").status_code == write
    assert client.patch(s.base + "status/", {"enabled": False}, format="json").status_code == write
    assert client.post(s.versions, version_payload(s.parent), format="json").status_code == (
        201 if write == 200 else write
    )


@pytest.mark.parametrize("operation", ["create", "publish", "status"])
def test_real_csrf_and_suspended_tenant(world, client_for, operation):
    s = setup(world, client_for)
    endpoint = (
        s.versions
        if operation == "create"
        else publish_url(s)
        if operation == "publish"
        else s.base + "status/"
    )
    data = (
        version_payload(s.parent)
        if operation == "create"
        else {}
        if operation == "publish"
        else {"enabled": False}
    )
    for mode in ("csrf", "tenant", "revoked"):
        if mode == "tenant":
            Tenant.objects.filter(pk=s.a.id).update(status="SUSPENDED")
        if mode == "revoked":
            Tenant.objects.filter(pk=s.a.id).update(status="ACTIVE")
            Membership.objects.filter(tenant_id=s.a.id, user=s.users["ma"]).update(
                status="INACTIVE"
            )
        client = client_for(s.users["ma"], csrf=mode != "csrf")
        method = client.patch if operation == "status" else client.post
        assert method(endpoint, data, format="json").status_code == 403
    assert not AuditEvent.objects.filter(
        action__in=["policy.version.create", "policy.version.publish", "policy.status.change"],
        outcome="SUCCESS",
    ).exists()


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.0, "1", None, 2**31])
def test_strict_expected_version(world, client_for, value):
    s = setup(world, client_for)
    data = version_payload(s.parent)
    data["expected_latest_version"] = value
    assert s.client.post(s.versions, data, format="json").status_code == 400
    assert NegotiationPolicyVersion.objects.count() == 1


@pytest.mark.parametrize("value", ["true", "false", 0, 1, None, [], {}])
def test_strict_enabled(world, client_for, value):
    s = setup(world, client_for)
    assert s.client.patch(s.base + "status/", {"enabled": value}, format="json").status_code == 400


@pytest.mark.parametrize(
    "operation,field",
    [
        ("create", "version"),
        ("create", "created_by"),
        ("create", "policy_id"),
        ("create", "status"),
        ("create", "published_at"),
        ("publish", "terms"),
        ("publish", "effective_from"),
        ("publish", "status"),
        ("publish", "actor"),
        ("status", "name"),
    ],
)
def test_unknown_fields(world, client_for, operation, field):
    s = setup(world, client_for)
    data = (
        version_payload(s.parent)
        if operation == "create"
        else {"enabled": False}
        if operation == "status"
        else {}
    )
    data[field] = "forbidden"
    endpoint = (
        s.versions
        if operation == "create"
        else s.base + "status/"
        if operation == "status"
        else publish_url(s)
    )
    method = s.client.patch if operation == "status" else s.client.post
    assert method(endpoint, data, format="json").status_code == 400
    event = AuditEvent.objects.filter(
        action="policy.version." + operation if operation != "status" else "policy.status.change"
    ).last()
    assert (
        event
        and event.outcome == "DENIED"
        and event.target_id is None
        and event.target_type is None
    )


def test_conflict_superseded_and_full_snapshot(world, client_for):
    s = setup(world, client_for)
    data = version_payload(s.parent)
    for field in ("expected_latest_version", "terms", "criteria", "priority"):
        incomplete = dict(data)
        incomplete.pop(field)
        assert s.client.post(s.versions, incomplete, format="json").status_code == 400
    response = s.client.post(s.versions, data, format="json")
    assert response.status_code == 201
    stale = s.client.post(s.versions, data, format="json")
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    superseded = s.client.post(publish_url(s), {}, format="json")
    assert superseded.status_code == 409 and superseded.json()["code"] == "draft_superseded"
    assert NegotiationPolicyVersion.objects.get(pk=s.result.latest_version.id).status == "DRAFT"


@pytest.mark.parametrize(
    "query",
    [
        "?offset=-1",
        "?limit=0",
        "?limit=101",
        "?offset=1.0",
        "?status=ACTIVE",
        "?foo=bar",
        "?status=DRAFT&status=DRAFT",
        "?limit=1&limit=2",
        "?creditor_id=abc",
    ],
)
def test_invalid_version_queries(world, client_for, query):
    s = setup(world, client_for)
    assert s.client.get(s.versions + query).status_code == 400


def test_sql_pagination_and_foreign_version_scope(world, client_for):
    s = setup(world, client_for)
    for number in range(1, 5):
        assert (
            s.client.post(s.versions, version_payload(s.parent, number), format="json").status_code
            == 201
        )
    with CaptureQueriesContext(connection) as captured:
        response = s.client.get(s.versions + "?offset=1&limit=2&status=DRAFT")
    assert response.status_code == 200
    assert [v["version"] for v in response.json()["results"]] == [4, 3]
    assert response.json()["count"] == 5
    assert any("LIMIT 2 OFFSET 1" in q["sql"] for q in captured.captured_queries)
    foreign = create(s.a, s.users["ma"], s.parent, reference="other")
    for identity in (uuid4(), foreign.latest_version.id):
        assert s.client.get(s.versions + str(identity) + "/").status_code == 404
        assert s.client.post(publish_url(s, identity), {}, format="json").status_code == 404
    other = create(s.b, s.users["mb"], creditor(s.b))
    assert s.client.get(s.versions + str(other.latest_version.id) + "/").status_code == 404
    assert (
        s.client.post(publish_url(s, other.latest_version.id), {}, format="json").status_code == 404
    )
    for method in (s.client.patch, s.client.delete):
        assert (
            method(
                s.versions + str(s.result.latest_version.id) + "/", {}, format="json"
            ).status_code
            == 405
        )


def test_disabled_policy_inactive_parents_and_historical_replay(world, client_for):
    s = setup(world, client_for, True)
    assert s.client.post(publish_url(s), {}, format="json").status_code == 200
    published = s.client.get(s.versions + str(s.result.latest_version.id) + "/").json()
    assert s.client.patch(s.base + "status/", {"enabled": False}, format="json").status_code == 200
    events = AuditEvent.objects.filter(action="policy.status.change", outcome="SUCCESS")
    assert events.count() == 1 and events.get().target_type == "POLICY"
    stamp = NegotiationPolicy.objects.get(pk=s.result.policy.id).updated_at
    assert s.client.patch(s.base + "status/", {"enabled": False}, format="json").status_code == 200
    assert (
        events.count() == 1
        and NegotiationPolicy.objects.get(pk=s.result.policy.id).updated_at == stamp
    )
    assert s.repo.get_effective_version(s.context, s.result.policy.id, timezone.now()) is None
    assert s.client.post(s.versions, version_payload(s.parent), format="json").status_code == 201
    new_id = s.client.get(s.versions).json()["results"][0]["id"]
    response = s.client.post(publish_url(s, new_id), {}, format="json")
    assert response.status_code == 409 and response.json()["code"] == "policy_disabled"
    Creditor.objects.filter(pk=s.parent.id).update(status="INACTIVE")
    Portfolio.objects.filter(pk=s.grouping.id).update(status="INACTIVE")
    assert s.client.post(publish_url(s), {}, format="json").json() == {
        "replayed": True,
        "version": published,
    }
    assert s.client.get(s.versions).status_code == 200
    assert s.client.patch(s.base + "status/", {"enabled": True}, format="json").status_code == 409
    assert s.client.post(s.versions, version_payload(s.parent, 2), format="json").status_code == 409
    Creditor.objects.filter(pk=s.parent.id).update(status="ACTIVE")
    Portfolio.objects.filter(pk=s.grouping.id).update(status="ACTIVE")
    assert s.client.patch(s.base + "status/", {"enabled": True}, format="json").status_code == 200
    assert s.client.get(s.versions + str(s.result.latest_version.id) + "/").json() == published


@pytest.mark.parametrize(
    "mode,code",
    [
        ("past", "publication_retroactive"),
        ("end", "invalid_effective_interval"),
        ("order", "publication_order_conflict"),
        ("same", "publication_order_conflict"),
    ],
)
def test_publication_conflicts_preserve_draft(world, client_for, monkeypatch, mode, code):
    s = setup(world, client_for)
    now = timezone.now() + timedelta(hours=1)
    start = now + timedelta(days=2)
    repo = DjangoPolicyRepository(clock=lambda: now)
    command = CreateVersionCommand(1, terms(), SelectionCriteria(), 100, start)
    v2 = repo.create_version(s.context, s.result.policy.id, command)
    assert not repo.publish_version(s.context, s.result.policy.id, v2.id).replayed
    effective_from = (
        now - timedelta(minutes=1)
        if mode == "past"
        else now + timedelta(days=1)
        if mode == "order"
        else start
        if mode == "same"
        else None
    )
    end = now if mode == "end" else None
    draft = repo.create_version(
        s.context,
        s.result.policy.id,
        CreateVersionCommand(2, terms(), SelectionCriteria(), 100, effective_from, end),
    )
    # Use the isolated clock so expiration/order cases are deterministic.
    from modules.policy.domain.exceptions import PolicyVersionConflictError

    with pytest.raises(PolicyVersionConflictError) as error:
        repo.publish_version(s.context, s.result.policy.id, draft.id)
    assert error.value.code == code
    monkeypatch.setattr("modules.policy.interfaces.api.views.DjangoPolicyRepository", lambda: repo)
    response = s.client.post(publish_url(s, draft.id), {}, format="json")
    assert response.status_code == 409 and response.json()["code"] == code
    assert NegotiationPolicyVersion.objects.get(pk=draft.id).status == "DRAFT"


def test_scheduled_effective_version_does_not_revive(world, client_for):
    s = setup(world, client_for)
    now = timezone.now() + timedelta(hours=1)
    repo = DjangoPolicyRepository(clock=lambda: now)
    first = repo.publish_version(s.context, s.result.policy.id, s.result.latest_version.id).version
    start, end = now + timedelta(days=2), now + timedelta(days=3)
    draft = repo.create_version(
        s.context,
        s.result.policy.id,
        CreateVersionCommand(1, terms(), SelectionCriteria(), 100, start, end),
    )
    second = repo.publish_version(s.context, s.result.policy.id, draft.id).version
    for instant, expected in [
        (now - timedelta(seconds=1), None),
        (now, first.id),
        (start - timedelta(microseconds=1), first.id),
        (start, second.id),
        (end - timedelta(microseconds=1), second.id),
        (end, None),
        (end + timedelta(days=1), None),
    ]:
        with CaptureQueriesContext(connection) as captured:
            result = repo.get_effective_version(s.context, s.result.policy.id, instant)
        assert (result.id if result else None) == expected
        assert any(
            "ORDER BY" in q["sql"] and "effective_from" in q["sql"] and "LIMIT 1" in q["sql"]
            for q in captured.captured_queries
        )
    assert second.effective_from == start and second.published_at == now


@pytest.mark.parametrize("mode", ["name", "version_time"])
@pytest.mark.parametrize("operation", ["get", "list", "versions", "detail", "create", "publish"])
def test_corrupt_persisted_history_is_sanitized_503(world, client_for, mode, operation):
    s = setup(world, client_for)
    if mode == "name":
        NegotiationPolicy.objects.filter(pk=s.result.policy.id).update(name="bad\x01name")
    else:
        NegotiationPolicyVersion.objects.filter(pk=s.result.latest_version.id).update(
            created_at=s.result.policy.created_at - timedelta(seconds=1)
        )
    if operation == "get":
        response = s.client.get(s.base)
    elif operation == "list":
        response = s.client.get(url(s.a))
    elif operation == "versions":
        response = s.client.get(s.versions)
    elif operation == "detail":
        response = s.client.get(s.versions + str(s.result.latest_version.id) + "/")
    elif operation == "create":
        response = s.client.post(s.versions, version_payload(s.parent), format="json")
    else:
        response = s.client.post(publish_url(s), {}, format="json")
    assert response.status_code == 503, response.content
    assert (
        response.json()["code"] == "policy_state_unavailable"
        and "bad" not in response.content.decode()
    )


@pytest.mark.parametrize(
    "operation,failure",
    [
        (operation, failure)
        for operation in ("create", "publish", "status")
        for failure in ("audit", "root", "version", "outer")
        if (operation, failure) != ("status", "version")
    ],
)
def test_atomic_rollback_and_retry(world, client_for, monkeypatch, operation, failure):
    s = setup(world, client_for)
    before_root = NegotiationPolicy.objects.values().get()
    before_versions = list(NegotiationPolicyVersion.objects.values())
    before_events = AuditEvent.objects.filter(outcome="SUCCESS").count()

    def fail(*args, **kwargs):
        raise (
            AuditUnavailableError("synthetic") if failure == "audit" else DatabaseError("synthetic")
        )

    def execute():
        if operation == "create":
            return s.repo.create_version(
                s.context,
                s.result.policy.id,
                CreateVersionCommand(1, terms(), SelectionCriteria(), 100),
            )
        if operation == "publish":
            return s.repo.publish_version(s.context, s.result.policy.id, s.result.latest_version.id)
        return s.repo.change_status(s.context, s.result.policy.id, False)

    with monkeypatch.context() as patch:
        if failure == "audit":
            patch.setattr(
                "modules.policy.infrastructure.repositories.django_policy_repository.security_event",
                fail,
            )
        elif failure == "root":
            patch.setattr(NegotiationPolicy, "save", fail)
        elif failure == "version":
            patch.setattr(
                NegotiationPolicyVersion.objects, "create", fail
            ) if operation == "create" else patch.setattr(NegotiationPolicyVersion, "save", fail)
        with pytest.raises((AuditUnavailableError, DatabaseError)):
            with transaction.atomic():
                execute()
                if failure == "outer":
                    raise DatabaseError("outer")
    assert NegotiationPolicy.objects.values().get() == before_root
    assert list(NegotiationPolicyVersion.objects.values()) == before_versions
    assert AuditEvent.objects.filter(outcome="SUCCESS").count() == before_events
    execute()
    assert AuditEvent.objects.filter(outcome="SUCCESS").count() == before_events + 1


@pytest.mark.parametrize(
    "values,name",
    [
        ({"status": "PUBLISHED", "published_at": None}, "pv_publication_state"),
        ({"status": "PUBLISHED", "effective_from": None}, "pv_publication_state"),
        ({"status": "PUBLISHED", "backdate": True}, "pv_publication_state"),
        ({"status": "PUBLISHED", "retroactive": True}, "pv_publication_state"),
        ({"status": "DRAFT"}, "pv_publication_state"),
        ({"invalid_end": True}, "pv_effective_order"),
    ],
)
def test_publication_constraints(world, client_for, values, name):
    s = setup(world, client_for)
    now = timezone.now()
    data = {"status": "PUBLISHED", "published_at": now, "effective_from": now}
    for key in ("status", "published_at", "effective_from"):
        if key in values:
            data[key] = values[key]
    if values.get("backdate"):
        data["published_at"] = s.result.policy.created_at - timedelta(seconds=1)
    if values.get("retroactive"):
        data["effective_from"] = now - timedelta(seconds=1)
    if values.get("invalid_end"):
        data["effective_until"] = now
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationPolicyVersion.objects.filter(pk=s.result.latest_version.id).update(**data)
    assert (
        error.value.__cause__.sqlstate == "23514"
        and error.value.__cause__.diag.constraint_name == name
    )


@pytest.mark.parametrize(
    "method", ["create_version", "publish_version", "change_status", "get_version", "list_versions"]
)
@pytest.mark.parametrize("role", ["operator", "outsider", "no_actor"])
def test_direct_repository_callers_cannot_forge_authorization(world, client_for, method, role):
    from modules.identity.domain.exceptions import AccessDeniedError
    from modules.policy.domain.exceptions import InvalidPolicyError

    s = setup(world, client_for)
    user = s.users["oa"] if role == "operator" else s.users["mb"]
    context = TenantContext(s.a.id, None if role == "no_actor" else user.pk)
    args = {
        "create_version": (CreateVersionCommand(1, terms(), SelectionCriteria(), 100),),
        "publish_version": (s.result.latest_version.id,),
        "change_status": (False,),
        "get_version": (s.result.latest_version.id,),
        "list_versions": (VersionFilters(), 0, 20),
    }[method]
    if role == "operator" and method in ("get_version", "list_versions"):
        getattr(s.repo, method)(context, s.result.policy.id, *args)
    else:
        with pytest.raises((AccessDeniedError, InvalidPolicyError)):
            getattr(s.repo, method)(context, s.result.policy.id, *args)


@pytest.mark.parametrize("operation", ["create", "publish", "status"])
def test_http_audit_failure_rolls_back_and_returns_503(world, client_for, monkeypatch, operation):
    s = setup(world, client_for)
    before_success = AuditEvent.objects.filter(outcome="SUCCESS").count()

    def fail(*args, **kwargs):
        raise AuditUnavailableError("sensitive persistence details")

    monkeypatch.setattr(
        "modules.policy.infrastructure.repositories.django_policy_repository.security_event", fail
    )
    if operation == "create":
        response = s.client.post(s.versions, version_payload(s.parent), format="json")
    elif operation == "publish":
        response = s.client.post(publish_url(s), {}, format="json")
    else:
        response = s.client.patch(s.base + "status/", {"enabled": False}, format="json")
    assert response.status_code == 503 and b"sensitive" not in response.content
    assert NegotiationPolicyVersion.objects.count() == 1
    assert NegotiationPolicyVersion.objects.get().status == "DRAFT"
    assert NegotiationPolicy.objects.get().enabled
    assert AuditEvent.objects.filter(outcome="SUCCESS").count() == before_success
    assert AuditEvent.objects.filter(outcome="FAILURE").exists()


def test_replay_by_another_manager_requires_current_authorization(world, client_for):
    from modules.identity.infrastructure.django.models import User

    s = setup(world, client_for)
    assert s.client.post(publish_url(s), {}, format="json").status_code == 200
    user = User.objects.create_user("second-manager", password="synthetic")
    member = Membership.objects.create(
        id=uuid4(), user=user, tenant_id=s.a.id, role="MANAGER", status="ACTIVE"
    )
    client = client_for(user)
    replay = client.post(publish_url(s), {}, format="json")
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert (
        AuditEvent.objects.get(action="policy.version.publish", outcome="SUCCESS").actor_id
        == s.users["ma"].pk
    )
    Membership.objects.filter(pk=member.pk).update(role="OPERATOR")
    assert client.post(publish_url(s), {}, format="json").status_code == 403


def test_unique_publication_start_constraint(world, client_for):
    s = setup(world, client_for)
    first = s.repo.publish_version(
        s.context, s.result.policy.id, s.result.latest_version.id
    ).version
    second = s.repo.create_version(
        s.context, s.result.policy.id, CreateVersionCommand(1, terms(), SelectionCriteria(), 100)
    )
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        NegotiationPolicyVersion.objects.filter(pk=second.id).update(
            status="PUBLISHED",
            published_at=first.published_at,
            effective_from=first.effective_from,
            created_at=first.created_at,
        )
    assert error.value.__cause__.sqlstate == "23505"
    assert error.value.__cause__.diag.constraint_name == "pv_published_start_unique"


def test_clock_inconsistency_and_version_limit_fail_closed(world, client_for):
    from modules.policy.domain.exceptions import PolicyVersionConflictError

    s = setup(world, client_for)
    repo = DjangoPolicyRepository(clock=lambda: s.result.policy.created_at - timedelta(seconds=1))
    with pytest.raises(PolicyStateUnavailableError):
        repo.publish_version(s.context, s.result.policy.id, s.result.latest_version.id)
    NegotiationPolicyVersion.objects.filter(pk=s.result.latest_version.id).update(version=2**31 - 1)
    with pytest.raises(PolicyVersionConflictError) as error:
        s.repo.create_version(
            s.context,
            s.result.policy.id,
            CreateVersionCommand(2**31 - 1, terms(), SelectionCriteria(), 100),
        )
    assert error.value.code == "version_limit_reached"
    assert NegotiationPolicyVersion.objects.count() == 1


def test_real_consumer_session_cannot_access_version_lifecycle(world, client_for, consumer_client):
    from modules.debts.infrastructure.django.models import Customer
    from tests.integration.consumer_access.conftest import login
    from tests.integration.debts.conftest import create as customer

    s = setup(world, client_for)
    consumer = customer(s.a)
    login(consumer_client, s.a, Customer.objects.get(pk=consumer.id))
    assert consumer_client.get(s.versions).status_code == 403
    assert (
        consumer_client.get(s.versions + str(s.result.latest_version.id) + "/").status_code == 403
    )
    assert (
        consumer_client.post(s.versions, version_payload(s.parent), format="json").status_code
        == 403
    )
    assert consumer_client.post(publish_url(s), {}, format="json").status_code == 403
    assert (
        consumer_client.patch(s.base + "status/", {"enabled": False}, format="json").status_code
        == 403
    )


def test_corrupt_older_history_is_not_returned_partially(world, client_for):
    s = setup(world, client_for)
    s.repo.create_version(
        s.context, s.result.policy.id, CreateVersionCommand(1, terms(), SelectionCriteria(), 100)
    )
    NegotiationPolicyVersion.objects.filter(pk=s.result.latest_version.id).update(
        created_at=s.result.policy.created_at - timedelta(seconds=1)
    )
    response = s.client.get(s.versions + "?offset=0&limit=1")
    assert response.status_code == 503 and response.json()["code"] == "policy_state_unavailable"
    with pytest.raises(PolicyStateUnavailableError):
        s.repo.get_effective_version(s.context, s.result.policy.id, timezone.now())
