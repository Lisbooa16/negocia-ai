import secrets
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter
from modules.identity.domain.invitations import InvalidInvitationError
from modules.identity.infrastructure.django.models import Invitation, User
from modules.identity.infrastructure.repositories.invitations import DjangoInvitations, token_digest

pytestmark = pytest.mark.django_db


def pending(tenant, actor, email="new@example.com"):
    raw = secrets.token_urlsafe(32)
    row = Invitation.objects.create(
        tenant_id=tenant.id,
        invited_by=actor,
        email=email,
        role="OPERATOR",
        token_digest=token_digest(raw),
        expires_at=timezone.now() + timedelta(days=1),
    )
    return row, raw


@pytest.mark.parametrize("operation", ["issue", "accept"])
@pytest.mark.parametrize("failure", ["limited", "unavailable"])
@pytest.mark.parametrize("audit_available", [True, False])
def test_quota_failures_are_audited_without_secrets(
    world, login_client, settings, operation, failure, audit_available, caplog
):
    a, _, users, _ = world
    manager = login_client(users["ma"])
    if operation == "issue":
        client = manager
        url = f"/api/v1/tenants/{a.id}/invitations/"
        body = {"email": "private@example.com", "role": "OPERATOR"}
        settings.INVITATION_MANAGER_LIMIT = 1
    else:
        client = APIClient(enforce_csrf_checks=True)
        client.defaults["REMOTE_ADDR"] = uuid4().hex
        client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
        url = "/api/v1/auth/invitations/accept/"
        body = {"token": "s" * 43, "username": "private.user", "password": "Secret-Password-739!"}
        settings.INVITATION_TOKEN_LIMIT = 1
    if failure == "limited":
        assert client.post(url, body, format="json").status_code == (
            202 if operation == "issue" else 400
        )
    else:
        settings.LOGIN_REDIS_URL = "redis://127.0.0.1:1/15"
    before = Invitation.objects.count()
    append = DjangoAuditWriter.append

    def write(writer, event):
        if not audit_available:
            raise AuditUnavailableError()
        return append(writer, event)

    with patch.object(DjangoAuditWriter, "append", write):
        response = client.post(url, body, format="json")
    assert response.status_code == (429 if failure == "limited" else 503)
    if failure == "limited":
        assert int(response["Retry-After"]) > 0
    assert Invitation.objects.count() == before
    assert not User.objects.filter(username="private.user").exists()
    expected_reason = "RATE_LIMITED" if failure == "limited" else "RATE_LIMITER_UNAVAILABLE"
    events = AuditEvent.objects.filter(reason_code=expected_reason)
    if audit_available:
        event = events.get()
        assert event.action == (
            "invitation.create" if operation == "issue" else "invitation.accept"
        )
        assert event.outcome == ("DENIED" if failure == "limited" else "FAILURE")
        assert event.tenant_id == (a.id if operation == "issue" else None)
        assert event.actor_id == (users["ma"].pk if operation == "issue" else None)
        assert event.target_id is None
        for secret in body.values():
            assert secret not in str(event.metadata)
    else:
        assert not events.exists()
        assert "audit_write_unavailable" in caplog.text
    for secret in ("private@example.com", "s" * 43, "Secret-Password-739!"):
        assert secret not in caplog.text


@pytest.mark.parametrize("fail_action", [None, "invitation.delivery_failed", "invitation.revoke"])
def test_delivery_failure_and_revocation_share_mandatory_transaction(
    world, login_client, django_capture_on_commit_callbacks, fail_action, caplog
):
    a, _, users, _ = world
    client = login_client(users["ma"])
    append = DjangoAuditWriter.append

    def write(writer, event):
        if event.action == fail_action:
            raise AuditUnavailableError()
        return append(writer, event)

    with (
        patch.object(DjangoAuditWriter, "append", write),
        patch(
            "modules.identity.infrastructure.repositories.invitations.send_mail",
            side_effect=OSError("SMTP-private"),
        ),
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(
                f"/api/v1/tenants/{a.id}/invitations/",
                {"email": "private@example.com", "role": "OPERATOR"},
                format="json",
            )
    assert response.status_code == 202
    row = Invitation.objects.get()
    failure = AuditEvent.objects.filter(action="invitation.delivery_failed")
    revocation = AuditEvent.objects.filter(action="invitation.revoke")
    if fail_action is None:
        assert row.status == "REVOKED"
        event = failure.get()
        assert (event.outcome, event.reason_code) == ("FAILURE", "DELIVERY_UNAVAILABLE")
        assert (event.tenant_id, event.target_id, event.target_type) == (a.id, row.id, "INVITATION")
        assert event.correlation_id == revocation.get().correlation_id
        assert (
            event.correlation_id
            == AuditEvent.objects.get(action="invitation.create").correlation_id
        )
    else:
        assert row.status == "PENDING"
        assert not failure.exists() and not revocation.exists()
        assert "invitation_compensation_unavailable" in caplog.text
    assert "private@example.com" not in caplog.text and "SMTP-private" not in caplog.text


@pytest.mark.parametrize("constraint", ["email", "username"])
def test_expected_unique_conflicts_are_safe(world, constraint):
    a, _, users, _ = world
    user = users["none"]
    user.email = "existing@example.com"
    user.save()
    _, raw = pending(a, users["ma"], user.email if constraint == "email" else "new@example.com")
    with pytest.raises(InvalidInvitationError):
        DjangoInvitations().accept(raw, username=user.username, password="Secret-Password-739!")
    assert Invitation.objects.get().status == "PENDING"


def test_unexpected_integrity_error_is_not_an_invalid_invitation(world):
    a, _, users, _ = world
    _, raw = pending(a, users["ma"])
    unexpected = IntegrityError("unexpected persistence failure")
    with patch.object(User, "save", side_effect=unexpected):
        with pytest.raises(IntegrityError) as caught, transaction.atomic():
            DjangoInvitations().accept(raw, username="new.user", password="Secret-Password-739!")
    assert caught.value is unexpected
    assert Invitation.objects.get().status == "PENDING"


def test_unexpected_integrity_error_returns_sanitized_persistence_failure(world, caplog):
    a, _, users, _ = world
    _, raw = pending(a, users["ma"])
    client = APIClient(enforce_csrf_checks=True)
    client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
    with patch.object(User, "save", side_effect=IntegrityError("sensitive-driver-detail")):
        response = client.post(
            "/api/v1/auth/invitations/accept/",
            {"token": raw, "username": "new.user", "password": "Secret-Password-739!"},
            format="json",
        )
    assert response.status_code == 503
    assert response.json()["code"] == "persistence_unavailable"
    event = AuditEvent.objects.get(action="invitation.accept")
    assert (event.outcome, event.reason_code) == ("FAILURE", "PERSISTENCE_FAILURE")
    assert "sensitive-driver-detail" not in caplog.text
    assert Invitation.objects.get().status == "PENDING"


def test_authenticated_accept_quota_audit_keeps_actor_without_inventing_tenant(
    world, login_client, settings
):
    _, _, users, _ = world
    client = login_client(users["ma"])
    settings.INVITATION_TOKEN_LIMIT = 1
    body = {"token": "s" * 43}
    url = "/api/v1/auth/invitations/accept/"
    assert client.post(url, body, format="json").status_code == 400
    assert client.post(url, body, format="json").status_code == 429
    event = AuditEvent.objects.get(reason_code="RATE_LIMITED")
    assert event.actor_id == users["ma"].pk and event.actor_verified
    assert event.tenant_id is None and event.target_id is None


@pytest.mark.parametrize(
    "result,wrong_action",
    [
        ("limited", "invitation.delivery_failed"),
        ("rate_limiter_unavailable", "auth.login"),
        ("delivery_unavailable", "invitation.accept"),
    ],
)
def test_database_restricts_new_failure_reason_combinations(result, wrong_action):
    from modules.audit.infrastructure.service import record

    action = (
        "invitation.delivery_failed" if result == "delivery_unavailable" else "invitation.create"
    )
    record(action, result=result)
    event = AuditEvent.objects.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(action=wrong_action)
