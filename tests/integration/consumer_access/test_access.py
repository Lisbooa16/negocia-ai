from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
from modules.consumer_access.application.context import ConsumerContext
from modules.consumer_access.domain.entities import ConsumerAccessError
from modules.consumer_access.infrastructure.debt_reader import DjangoConsumerDebtReader
from modules.consumer_access.infrastructure.django.apps import ConsumerAccessConfig
from modules.consumer_access.infrastructure.django.models import (
    ConsumerGrant,
    ConsumerSession,
    ConsumerVerification,
)
from modules.consumer_access.infrastructure.providers import UnavailableIdentityVerifier
from modules.consumer_access.infrastructure.store import DjangoConsumerAccessStore
from modules.identity.infrastructure.django.models import User
from modules.tenancy.application.tenant_context import TenantContext

from .conftest import SyntheticAuthority, debt, issue, login

pytestmark = pytest.mark.django_db
BASE = "/api/v1/consumer/"


def fail(*args, **kwargs):
    raise AuditUnavailableError("synthetic")


def test_default_closed_and_no_provider(settings):
    from django.core.exceptions import ImproperlyConfigured

    import modules.consumer_access.infrastructure.django as app_module

    assert not settings.CONSUMER_ACCESS_ENABLED
    for path in ["auth/csrf/", "auth/exchange/", "auth/logout/", "debts/"]:
        response = APIClient().get(BASE + path)
        assert response.status_code == 503
        assert "no-store" in response["Cache-Control"]
    with pytest.raises(ConsumerAccessError):
        UnavailableIdentityVerifier().verify("arbitrary")
    settings.CONSUMER_ACCESS_ENABLED = True
    with pytest.raises(ImproperlyConfigured):
        ConsumerAccessConfig("modules.consumer_access.infrastructure.django", app_module).ready()


def test_independent_cookie_exchange_replay_and_digest(world, consumer_client):
    a, _, a1, *_ = world
    staff = User.objects.create_user(uuid4().hex)
    consumer_client.force_login(staff)
    staff_cookie = consumer_client.cookies["sessionid"].value
    grant_id, token = issue(a, a1)
    response = consumer_client.post(BASE + "auth/exchange/", {"token": token}, format="json")
    assert response.status_code == 200
    assert set(response.json()) == {"authenticated", "expires_at"}
    cookie = response.cookies["negocia_consumer_session"]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
    assert cookie["path"] == BASE and not cookie["domain"]
    assert consumer_client.cookies["sessionid"].value == staff_cookie
    session = ConsumerSession.objects.get()
    grant = ConsumerGrant.objects.get(id=grant_id)
    assert grant.token_digest != token and session.session_digest != cookie.value
    assert token not in str(list(ConsumerGrant.objects.values()))
    assert cookie.value not in str(list(ConsumerSession.objects.values()))
    assert token not in str(list(AuditEvent.objects.values()))
    replay = consumer_client.post(BASE + "auth/exchange/", {"token": token}, format="json")
    assert replay.status_code == 403 and replay.json() == {"code": "invalid_credentials"}
    assert ConsumerSession.objects.count() == 1
    event = AuditEvent.objects.get(action="consumer.grant.consume", outcome="SUCCESS")
    assert event.actor_kind == "CONSUMER" and event.actor_id is None and event.actor_verified
    assert event.consumer_actor_id == a1.id and event.consumer_session_id == session.id
    assert event.target_type == "CONSUMER_GRANT" and event.target_id == grant.id


@pytest.mark.parametrize(
    "state", ["expired", "revoked", "verification_expired", "verification_revoked", "suspended"]
)
def test_invalid_exchange_states_are_equivalent(world, consumer_client, state):
    a, _, a1, *_ = world
    _, token = issue(a, a1)
    now = timezone.now()
    if state == "expired":
        ConsumerGrant.objects.update(
            issued_at=now - timedelta(hours=1), expires_at=now - timedelta(seconds=1)
        )
    elif state == "revoked":
        ConsumerGrant.objects.update(status="REVOKED", revoked_at=now)
    elif state == "verification_expired":
        ConsumerVerification.objects.update(
            verified_at=now - timedelta(hours=1), expires_at=now - timedelta(seconds=1)
        )
    elif state == "verification_revoked":
        ConsumerVerification.objects.update(status="REVOKED", revoked_at=now)
    else:
        a.status = "SUSPENDED"
        a.save()
    response = consumer_client.post(BASE + "auth/exchange/", {"token": token}, format="json")
    assert response.status_code == 403 and response.json() == {"code": "invalid_credentials"}
    assert not ConsumerSession.objects.exists()


@pytest.mark.parametrize("path", ["auth/exchange/", "auth/logout/"])
@pytest.mark.parametrize("csrf", ["missing", "invalid"])
def test_csrf_precedes_quota(world, consumer_client, monkeypatch, path, csrf):
    calls = []
    monkeypatch.setattr(
        "modules.consumer_access.interfaces.api.views.RedisConsumerRateLimiter.consume",
        lambda *args, **kw: calls.append(1),
    )
    client = APIClient(enforce_csrf_checks=True)
    if csrf == "invalid":
        client.get(BASE + "auth/csrf/")
        client.credentials(HTTP_X_CSRFTOKEN="a" * 64)
    response = client.post(BASE + path, {"token": "arbitrary"}, format="json")
    assert response.status_code == 403 and response.json() == {"code": "csrf_failed"}
    assert calls == []


def test_exchange_audit_failure_rolls_back(world, consumer_client, monkeypatch):
    a, _, a1, *_ = world
    grant_id, token = issue(a, a1)
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    response = consumer_client.post(BASE + "auth/exchange/", {"token": token}, format="json")
    assert response.status_code == 503 and "negocia_consumer_session" not in response.cookies
    assert ConsumerGrant.objects.get(id=grant_id).status == "ISSUED"
    assert not ConsumerSession.objects.exists()


@pytest.mark.parametrize("status", [429, 503])
def test_exchange_rate_failure_precedes_grant_lookup(world, consumer_client, monkeypatch, status):
    from modules.consumer_access.infrastructure.security.credentials import generate_grant

    def limited(*args, **kwargs):
        raise ConsumerAccessError(
            "rate_limited" if status == 429 else "rate_limiter_unavailable",
            status,
            123 if status == 429 else 0,
        )

    def forbidden_lookup(*args, **kwargs):
        raise AssertionError("Grant lookup happened before rate limit")

    monkeypatch.setattr(
        "modules.consumer_access.interfaces.api.views.RedisConsumerRateLimiter.consume", limited
    )
    monkeypatch.setattr(DjangoConsumerAccessStore, "exchange", forbidden_lookup)
    response = consumer_client.post(
        BASE + "auth/exchange/", {"token": generate_grant()}, format="json"
    )
    assert response.status_code == status
    if status == 429:
        assert response["Retry-After"] == "123"
    assert "no-store" in response["Cache-Control"]


def test_session_survives_consumed_grant_expiry_and_cookie_is_secure(
    world, consumer_client, settings
):
    a, _, a1, *_ = world
    settings.CONSUMER_COOKIE_SECURE = True
    response = login(consumer_client, a, a1)
    assert response.cookies["negocia_consumer_session"]["secure"]
    from unittest.mock import patch

    now = timezone.now()
    with patch(
        "modules.consumer_access.infrastructure.store.timezone.now",
        return_value=now + timedelta(minutes=11),
    ):
        assert DjangoConsumerAccessStore().resolve(
            response.cookies["negocia_consumer_session"].value
        )


def test_session_expiry_capped_by_verification(world, consumer_client):
    a, _, a1, *_ = world
    _, token = issue(a, a1)
    expires = timezone.now() + timedelta(seconds=50)
    ConsumerVerification.objects.update(expires_at=expires)
    ConsumerGrant.objects.update(expires_at=expires)
    response = consumer_client.post(BASE + "auth/exchange/", {"token": token}, format="json")
    assert response.status_code == 200
    assert ConsumerSession.objects.get().expires_at == expires
    assert 0 < int(response.cookies["negocia_consumer_session"]["max-age"]) <= 50


def test_unknown_logout_is_idempotent_without_session_disclosure(consumer_client):
    from modules.consumer_access.infrastructure.security.credentials import generate_session

    for token in ["arbitrary", generate_session()]:
        consumer_client.cookies["negocia_consumer_session"] = token
        assert consumer_client.post(BASE + "auth/logout/", {}, format="json").status_code == 204


def test_framework_errors_stay_in_consumer_boundary(world, consumer_client):
    a, _, a1, *_ = world
    login(consumer_client, a, a1)
    response = consumer_client.put(BASE + "debts/", {}, format="json")
    assert response.status_code == 405 and response.json() == {"code": "request_rejected"}
    response = consumer_client.post(BASE + "auth/exchange/", "not-json", content_type="text/plain")
    assert response.status_code == 415 and response.json() == {"code": "request_rejected"}
    response = consumer_client.post(BASE + "auth/exchange/", "{", content_type="application/json")
    assert response.status_code == 400 and response.json() == {"code": "invalid_request"}


@pytest.mark.parametrize("change", ["grant", "verification", "tenant", "session", "expired"])
def test_next_request_revalidates(world, consumer_client, change):
    a, _, a1, *_ = world
    login(consumer_client, a, a1)
    store = DjangoConsumerAccessStore(SyntheticAuthority())
    session = ConsumerSession.objects.get()
    if change == "grant":
        store.revoke(a.id, session.grant_id, "grant")
        assert ConsumerGrant.objects.get().consumed_at is not None
    elif change == "verification":
        store.revoke(a.id, session.verification_id, "verification")
    elif change == "tenant":
        a.status = "SUSPENDED"
        a.save()
    elif change == "session":
        store.logout(consumer_client.cookies["negocia_consumer_session"].value)
    else:
        ConsumerSession.objects.update(
            created_at=timezone.now() - timedelta(hours=1),
            expires_at=timezone.now() - timedelta(seconds=1),
        )
    assert consumer_client.get(BASE + "debts/").status_code == 403


def test_logout_commits_even_when_audit_fails_and_preserves_staff(
    world, consumer_client, monkeypatch
):
    a, _, a1, *_ = world
    user = User.objects.create_user(uuid4().hex)
    consumer_client.force_login(user)
    staff_cookie = consumer_client.cookies["sessionid"].value
    login(consumer_client, a, a1)
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    for _ in range(2):
        response = consumer_client.post(BASE + "auth/logout/", {}, format="json")
        assert response.status_code == 204
        assert response.cookies["negocia_consumer_session"]["path"] == BASE
        assert consumer_client.cookies["sessionid"].value == staff_cookie
    assert ConsumerSession.objects.get().revoked_at is not None


def test_isolation_visibility_allowlist_and_audit(world, consumer_client):
    a, b, a1, a2, b1 = world
    visible = [debt(a, a1), debt(a, a1)]
    hidden = [debt(a, a2), debt(b, b1)]
    for mode in ["settled", "cancelled", "creditor", "portfolio"]:
        row = debt(a, a1)
        if mode == "settled":
            row.status = "SETTLED"
            row.outstanding_amount = 0
            row.save()
        elif mode == "cancelled":
            row.status = "CANCELLED"
            row.save()
        elif mode == "creditor":
            row.creditor.status = "INACTIVE"
            row.creditor.save()
        else:
            row.portfolio.status = "INACTIVE"
            row.portfolio.save()
        hidden.append(row)
    login(consumer_client, a, a1)
    response = consumer_client.get(BASE + "debts/")
    assert response.status_code == 200
    page = response.json()
    assert page["count"] == 2 and {x["id"] for x in page["results"]} == {str(x.id) for x in visible}
    assert set(page["results"][0]) == {
        "id",
        "creditor_name",
        "outstanding_amount",
        "currency",
        "due_date",
        "balance_version",
    }
    assert page["results"][0]["outstanding_amount"] == "120.00"
    assert "no-store" in response["Cache-Control"] and "Cookie" in response["Vary"]
    assert response["X-Correlation-ID"]
    assert AuditEvent.objects.filter(action="consumer.debt.list", outcome="SUCCESS").count() == 1
    for row_id in [uuid4(), *(x.id for x in hidden)]:
        result = consumer_client.get(BASE + f"debts/{row_id}/")
        assert result.status_code == 404 and result.json() == {"code": "not_found"}
    assert not AuditEvent.objects.filter(action="consumer.debt.read", outcome="SUCCESS").exists()
    own = consumer_client.get(BASE + f"debts/{visible[0].id}/")
    assert own.status_code == 200
    assert (
        AuditEvent.objects.get(action="consumer.debt.read", outcome="SUCCESS").target_id
        == visible[0].id
    )


def test_read_audit_outage_hides_financial_data(world, consumer_client, monkeypatch):
    a, _, a1, *_ = world
    row = debt(a, a1)
    login(consumer_client, a, a1)
    monkeypatch.setattr(DjangoAuditWriter, "append", fail)
    for path in ["debts/", f"debts/{row.id}/"]:
        response = consumer_client.get(BASE + path)
        assert response.status_code == 503
        assert "outstanding_amount" not in response.json()


def test_context_cannot_be_forged_or_replaced(world):
    a, b, a1, a2, _b1 = world
    row = debt(a, a1)
    _, token = issue(a, a1)
    store = DjangoConsumerAccessStore()
    credential, _ = store.exchange(token)
    context = store.resolve(credential)
    reader = DjangoConsumerDebtReader()
    for candidate in [
        TenantContext(a.id),
        ConsumerContext(context.principal, "arbitrary"),
        replace(context, principal=replace(context.principal, customer_id=a2.id)),
        replace(context, principal=replace(context.principal, tenant_id=b.id)),
    ]:
        with pytest.raises(ConsumerAccessError):
            reader.get_by_id(candidate, row.id)
    with pytest.raises(ConsumerAccessError):
        DjangoConsumerAccessStore().revoke(a.id, context.principal.grant_id, "grant")


@pytest.mark.parametrize(
    "query",
    [
        "tenant_id=arbitrary",
        "customer_id=arbitrary",
        "cpf=00000000191",
        "limit=101",
        "offset=-1",
        "limit=0",
    ],
)
def test_query_manipulation_rejected(world, consumer_client, query):
    a, _, a1, *_ = world
    login(consumer_client, a, a1)
    assert consumer_client.get(BASE + "debts/?" + query).status_code == 400


def test_staff_and_consumer_do_not_substitute_each_other(world, consumer_client):
    a, _, a1, *_ = world
    user = User.objects.create_user(uuid4().hex, is_superuser=True, is_staff=True)
    consumer_client.force_login(user)
    assert consumer_client.get(BASE + "debts/").status_code == 403
    consumer_client.logout()
    login(consumer_client, a, a1)
    assert consumer_client.get("/api/v1/auth/me/").status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"cpf": "00000000191"},
        {"token": "00000000191"},
        {"token": None},
        {"token": "a" * 5000},
        {"token": uuid4().hex},
    ],
)
def test_identifiers_cannot_authenticate(world, consumer_client, body):
    response = consumer_client.post(BASE + "auth/exchange/", body, format="json")
    assert response.status_code in (400, 413)
    assert not ConsumerSession.objects.exists()


def test_sql_pagination_and_current_balance(world, consumer_client, django_assert_num_queries):
    from modules.debts.infrastructure.django.models import DebtBalanceVersion

    a, _, a1, *_ = world
    rows = [debt(a, a1) for _ in range(3)]
    row = rows[1]
    with transaction.atomic():
        row.balance_version = 2
        row.outstanding_amount = "130.00"
        row.save()
        DebtBalanceVersion.objects.create(
            id=uuid4(),
            tenant=a,
            debt=row,
            version=2,
            outstanding_amount="130.00",
            currency="BRL",
            status="OPEN",
            source="MANUAL",
            occurred_at=timezone.now(),
            actor_id=1,
            external_update_reference="synthetic",
            previous_outstanding_amount="120.00",
            previous_status="OPEN",
            reason_code="BALANCE_CORRECTION",
        )
    login(consumer_client, a, a1)
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as queries:
        result = consumer_client.get(BASE + "debts/?offset=1&limit=1").json()
    assert result["count"] == 3 and len(result["results"]) == 1
    assert result["results"][0]["outstanding_amount"] == "130.00"
    assert result["results"][0]["balance_version"] == 2
    assert any("LIMIT 1 OFFSET 1" in q["sql"] for q in queries.captured_queries)
    assert consumer_client.get(BASE + "debts/?offset=100").json()["results"] == []
    row.outstanding_amount = "140.00"
    row.save()
    assert consumer_client.get(BASE + f"debts/{row.id}/").status_code == 503
