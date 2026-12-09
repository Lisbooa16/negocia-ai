from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.django.models import AuditEvent
from modules.identity.infrastructure.django.models import Invitation, Membership, User
from modules.identity.infrastructure.repositories.invitations import DjangoInvitations, token_digest
from modules.identity.infrastructure.security.authorized_operation import authorized_operation

pytestmark = pytest.mark.django_db


def memberships(tenant):
    return f"/api/v1/tenants/{tenant.id}/memberships/"


def invitations(tenant):
    return f"/api/v1/tenants/{tenant.id}/invitations/"


ACCEPT = "/api/v1/auth/invitations/accept/"


def anonymous():
    client = APIClient(enforce_csrf_checks=True)
    client.defaults["REMOTE_ADDR"] = uuid4().hex
    client.credentials(HTTP_X_CSRFTOKEN=client.get("/api/v1/auth/csrf/").json()["csrf_token"])
    return client


def issue(client, tenant, email, capture, role="OPERATOR"):
    with capture(execute=True):
        response = client.post(invitations(tenant), {"email": email, "role": role}, format="json")
    assert response.status_code == 202, response.content
    return mail.outbox[-1].body.splitlines()[-1]


@pytest.mark.parametrize(
    "who,code",
    [("ma", 200), ("oa", 403), ("mb", 403), ("none", 403), ("super", 403), ("disabled", 403)],
)
def test_membership_rbac(world, login_client, who, code):
    a, _, users, _ = world
    client = login_client(users[who])
    assert client.get(memberships(a)).status_code == code


def test_membership_page_and_scope(world, login_client):
    a, b, users, _ = world
    client = login_client(users["ma"])
    response = client.get(memberships(a), {"role": "MANAGER", "limit": 1, "offset": 1})
    assert response.status_code == 200
    assert len(response.json()["results"]) == 1
    assert set(response.json()["results"][0]) == {
        "id",
        "username",
        "role",
        "status",
        "created_at",
        "updated_at",
    }
    for query in ({"limit": 101}, {"role": "ADMIN"}, {"status": "bad"}, {"email": "x"}):
        assert client.get(memberships(a), query).status_code == 400
    foreign = Membership.objects.filter(tenant_id=b.id).first()
    assert client.get(memberships(a) + f"{foreign.id}/").status_code == 404
    assert client.get(memberships(a) + f"{uuid4()}/").status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "bad"},
        {"password": "bad"},
        {"user_id": 1},
        {"tenant_id": str(uuid4())},
        {"role": "ADMIN"},
        {"status": "bad"},
    ],
)
def test_membership_rejects_identity_changes(world, login_client, payload):
    a, _, users, _ = world
    row = Membership.objects.get(tenant_id=a.id, user=users["oa"])
    assert (
        login_client(users["ma"])
        .patch(memberships(a) + f"{row.id}/", payload, format="json")
        .status_code
        == 400
    )


def test_membership_mutation_noop_revoke_and_reactivate(world, login_client):
    a, _, users, _ = world
    client, operator = login_client(users["ma"]), login_client(users["oa"])
    row = Membership.objects.get(tenant_id=a.id, user=users["oa"])
    url = memberships(a) + f"{row.id}/"
    before = row.updated_at
    assert client.patch(url, {"role": "OPERATOR"}, format="json").status_code == 200
    row.refresh_from_db()
    assert row.updated_at == before
    assert not AuditEvent.objects.filter(action="membership.change_role").exists()
    assert (
        client.patch(url, {"role": "MANAGER", "status": "INACTIVE"}, format="json").status_code
        == 200
    )
    assert operator.get(f"/api/v1/tenants/{a.id}/creditors/").status_code == 403
    assert (
        AuditEvent.objects.filter(
            action__in=["membership.change_role", "membership.change_status"]
        ).count()
        == 2
    )
    assert client.patch(url, {"status": "ACTIVE"}, format="json").status_code == 200
    users["oa"].refresh_from_db()
    assert users["oa"].is_active


@pytest.mark.parametrize(
    "payload",
    [{"role": "OPERATOR"}, {"status": "INACTIVE"}, {"role": "OPERATOR", "status": "INACTIVE"}],
)
def test_last_manager(world, login_client, payload):
    a, _, users, _ = world
    Membership.objects.filter(tenant_id=a.id, user=users["dual"]).update(status="INACTIVE")
    row = Membership.objects.get(tenant_id=a.id, user=users["ma"])
    response = login_client(users["ma"]).patch(
        memberships(a) + f"{row.id}/", payload, format="json"
    )
    assert response.status_code == 409
    row.refresh_from_db()
    assert (row.role, row.status) == ("MANAGER", "ACTIVE")


def test_new_identity_acceptance_replay_and_audit(
    world, login_client, django_capture_on_commit_callbacks
):
    a, _, users, _ = world
    raw = issue(
        login_client(users["ma"]), a, " New@Example.com ", django_capture_on_commit_callbacks
    )
    row = Invitation.objects.get(email="new@example.com")
    assert row.token_digest == token_digest(raw) and raw not in repr(row.__dict__)
    assert not User.objects.filter(email=row.email).exists()
    client = anonymous()
    body = {"token": raw, "username": "new.identity", "password": "Synthetically-Secure-983!"}
    response = client.post(ACCEPT, body, format="json")
    assert response.status_code == 201, response.content
    user = User.objects.get(email=row.email)
    assert user.check_password(body["password"])
    assert Membership.objects.get(user=user, tenant_id=a.id).role == "OPERATOR"
    assert client.get("/api/v1/auth/me/").status_code == 403
    assert client.post(ACCEPT, body, format="json").status_code == 400
    events = AuditEvent.objects.filter(
        action__in=["invitation.accept", "membership.create"], outcome="SUCCESS"
    )
    assert events.count() == 2
    assert not events.filter(actor_verified=True).exists()
    assert events.values("correlation_id").distinct().count() == 1
    assert all(event.tenant_id == a.id for event in events)
    assert not any(
        secret in str(list(events.values()))
        for secret in (raw, row.token_digest, row.email, body["password"])
    )


def test_existing_identity_requires_matching_session(
    world, login_client, django_capture_on_commit_callbacks
):
    a, _, users, _ = world
    user = users["mb"]
    user.email = "existing@example.com"
    user.save()
    raw = issue(login_client(users["ma"]), a, user.email, django_capture_on_commit_callbacks)
    assert (
        anonymous()
        .post(
            ACCEPT,
            {"token": raw, "username": "steal", "password": "No-Takeover-983!"},
            format="json",
        )
        .status_code
        == 400
    )
    assert login_client(users["oa"]).post(ACCEPT, {"token": raw}, format="json").status_code == 400
    assert login_client(user).post(ACCEPT, {"token": raw}, format="json").status_code == 201
    assert Membership.objects.get(tenant_id=a.id, user=user).role == "OPERATOR"
    assert Membership.objects.get(user=user, tenant_id=world[1].id).role == "MANAGER"


@pytest.mark.parametrize("state", ["expired", "revoked", "accepted", "tenant", "wrong"])
def test_unusable_invitations_are_generic(
    world, login_client, django_capture_on_commit_callbacks, state
):
    a, _, users, _ = world
    raw = issue(login_client(users["ma"]), a, "new@example.com", django_capture_on_commit_callbacks)
    row = Invitation.objects.get()
    if state == "expired":
        row.created_at = timezone.now() - timedelta(days=2)
        row.expires_at = timezone.now() - timedelta(days=1)
    elif state == "revoked":
        row.status, row.revoked_at = "REVOKED", timezone.now()
    elif state == "accepted":
        row.status, row.accepted_at = "ACCEPTED", timezone.now()
        row.accepted_by = users["ma"]
    elif state == "tenant":
        from modules.tenancy.infrastructure.django.models import Tenant

        Tenant.objects.filter(pk=a.id).update(status="SUSPENDED")
    else:
        raw = "x" * 43
    row.save()
    response = anonymous().post(
        ACCEPT,
        {"token": raw, "username": "new.identity", "password": "Synthetically-Secure-983!"},
        format="json",
    )
    assert response.status_code == 400
    assert response.json() == {
        "code": "invitation_unavailable",
        "detail": "Invitation unavailable.",
    }
    assert not User.objects.filter(username="new.identity").exists()


def test_reissue_and_existing_membership_unchanged(
    world, login_client, django_capture_on_commit_callbacks
):
    a, _, users, _ = world
    manager = login_client(users["ma"])
    user = users["oa"]
    user.email = "operator@example.com"
    user.save()
    old = issue(manager, a, user.email, django_capture_on_commit_callbacks)
    raw = issue(manager, a, user.email, django_capture_on_commit_callbacks, "MANAGER")
    assert old != raw and Invitation.objects.get(token_digest=token_digest(old)).status == "REVOKED"
    client = login_client(user)
    assert client.post(ACCEPT, {"token": raw}, format="json").status_code == 400
    row = Membership.objects.get(user=user, tenant_id=a.id)
    assert (row.role, row.status) == ("OPERATOR", "ACTIVE")


def test_email_failure_compensates(world, login_client, django_capture_on_commit_callbacks):
    a, _, users, _ = world
    client = login_client(users["ma"])
    with patch(
        "modules.identity.infrastructure.repositories.invitations.send_mail",
        side_effect=OSError("secret"),
    ):
        with django_capture_on_commit_callbacks(execute=True):
            assert (
                client.post(
                    invitations(a), {"email": "new@example.com", "role": "OPERATOR"}, format="json"
                ).status_code
                == 202
            )
    assert Invitation.objects.get().status == "REVOKED"
    assert AuditEvent.objects.filter(action="invitation.delivery_failed").count() == 1
    assert AuditEvent.objects.filter(action="invitation.revoke").count() == 1


def test_audit_failure_rolls_back_invitation_and_identity(
    world, login_client, django_capture_on_commit_callbacks
):
    a, _, users, _ = world
    manager = login_client(users["ma"])
    with patch(
        "modules.audit.infrastructure.service.DjangoAuditWriter.append",
        side_effect=AuditUnavailableError(),
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = manager.post(
                invitations(a), {"email": "new@example.com", "role": "OPERATOR"}, format="json"
            )
    assert response.status_code == 503
    assert not Invitation.objects.exists()
    raw = issue(manager, a, "new@example.com", django_capture_on_commit_callbacks)
    with patch(
        "modules.audit.infrastructure.service.DjangoAuditWriter.append",
        side_effect=AuditUnavailableError(),
    ):
        assert (
            anonymous()
            .post(
                ACCEPT,
                {"token": raw, "username": "rollback", "password": "Synthetically-Secure-983!"},
                format="json",
            )
            .status_code
            == 503
        )
    assert not User.objects.filter(username="rollback").exists()
    assert Invitation.objects.get().status == "PENDING"


def test_rollback_never_delivers(world, django_capture_on_commit_callbacks):
    a, _, users, _ = world
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError):
            with authorized_operation(
                users["ma"].pk, str(a.id), "membership:manage", write=True
            ) as context:
                DjangoInvitations().create(context, "new@example.com", "OPERATOR")
                raise RuntimeError()
    assert not Invitation.objects.exists()
    assert not getattr(mail, "outbox", [])


def test_csrf_anonymous_and_authenticated(world, login_client):
    a, _, users, _ = world
    assert APIClient(enforce_csrf_checks=True).post(ACCEPT, {}, format="json").status_code == 403
    client = login_client(users["ma"])
    client.credentials()
    assert client.post(invitations(a), {}, format="json").status_code == 403
    row = Membership.objects.get(user=users["oa"], tenant_id=a.id)
    assert client.patch(memberships(a) + f"{row.id}/", {}, format="json").status_code == 403
    assert client.post(ACCEPT, {}, format="json").status_code == 403


def test_email_database_uniqueness_and_legacy_blank():
    User.objects.create_user("one", email=" TEST@Example.com ")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("two", email="test@example.com")
    User.objects.create_user("blank-one")
    User.objects.create_user("blank-two")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.filter(username="blank-one").update(email="UPPER@example.com")


@pytest.mark.parametrize(
    "changes",
    [
        {"username": "bad space"},
        {"username": ""},
        {"password": "12345678"},
        {"password": "short"},
        {"email": "injected@example.com"},
        {"user_id": 1},
    ],
)
def test_new_user_validation_never_partially_creates(
    world, login_client, django_capture_on_commit_callbacks, changes
):
    a, _, users, _ = world
    raw = issue(login_client(users["ma"]), a, "new@example.com", django_capture_on_commit_callbacks)
    body = {
        "token": raw,
        "username": "new.identity",
        "password": "Synthetically-Secure-983!",
        **changes,
    }
    assert anonymous().post(ACCEPT, body, format="json").status_code == 400
    assert not User.objects.filter(email="new@example.com").exists()
    assert Invitation.objects.get().status == "PENDING"
    assert not AuditEvent.objects.filter(action="membership.create", outcome="SUCCESS").exists()


@pytest.mark.parametrize("field", ["role", "status"])
def test_membership_audit_failure_rolls_back_and_uses_correct_action(world, login_client, field):
    a, _, users, _ = world
    client = login_client(users["ma"])
    row = Membership.objects.get(user=users["oa"], tenant_id=a.id)
    original = row.updated_at
    creditor_events = AuditEvent.objects.filter(action__startswith="creditor.").count()
    with patch(
        "modules.audit.infrastructure.service.DjangoAuditWriter.append",
        side_effect=AuditUnavailableError(),
    ):
        response = client.patch(
            memberships(a) + f"{row.id}/",
            {field: "MANAGER" if field == "role" else "INACTIVE"},
            format="json",
        )
    assert response.status_code == 503
    row.refresh_from_db()
    assert (row.role, row.status, row.updated_at) == ("OPERATOR", "ACTIVE", original)
    assert AuditEvent.objects.filter(action__startswith="creditor.").count() == creditor_events


def test_inactive_global_identity_cannot_be_reactivated(world, login_client):
    a, _, users, _ = world
    row = Membership.objects.get(user=users["inactive"], tenant_id=a.id)
    row.status = "INACTIVE"
    row.save()
    response = login_client(users["ma"]).patch(
        memberships(a) + f"{row.id}/", {"status": "ACTIVE"}, format="json"
    )
    assert response.status_code == 400
    row.refresh_from_db()
    assert row.status == "INACTIVE"


def test_foreign_patch_and_unauthorized_invitation(world, login_client):
    a, b, users, _ = world
    row = Membership.objects.get(tenant_id=b.id, user=users["mb"])
    assert (
        login_client(users["ma"])
        .patch(memberships(a) + f"{row.id}/", {"role": "OPERATOR"}, format="json")
        .status_code
        == 404
    )
    for who in ("oa", "mb", "super", "none"):
        assert (
            login_client(users[who])
            .post(invitations(a), {"email": "new@example.com", "role": "MANAGER"}, format="json")
            .status_code
            == 403
        )
    assert not Invitation.objects.exists()


def test_invitation_creation_does_not_enumerate_accounts(
    world, login_client, django_capture_on_commit_callbacks
):
    a, _, users, _ = world
    user = users["mb"]
    user.email = "existing@example.com"
    user.save()
    client = login_client(users["ma"])
    with django_capture_on_commit_callbacks(execute=True):
        responses = [
            client.post(invitations(a), {"email": email, "role": "OPERATOR"}, format="json")
            for email in (user.email, "new@example.com")
        ]
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()


def test_delivery_failure_does_not_revoke_accepted_invitation(
    world, login_client, django_capture_on_commit_callbacks
):
    from modules.identity.infrastructure.repositories.invitations import deliver

    a, _, users, _ = world
    raw = issue(login_client(users["ma"]), a, "new@example.com", django_capture_on_commit_callbacks)
    assert (
        anonymous()
        .post(
            ACCEPT,
            {"token": raw, "username": "new.identity", "password": "Synthetically-Secure-983!"},
            format="json",
        )
        .status_code
        == 201
    )
    row = Invitation.objects.get()
    with patch(
        "modules.identity.infrastructure.repositories.invitations.send_mail", side_effect=OSError()
    ):
        deliver(row.id, row.tenant_id, row.email, raw)
    row.refresh_from_db()
    assert row.status == "ACCEPTED"
    assert not AuditEvent.objects.filter(action="invitation.revoke").exists()


def test_compensation_failure_alert_is_sanitized(
    world, login_client, django_capture_on_commit_callbacks, caplog
):
    a, _, users, _ = world
    client = login_client(users["ma"])
    with (
        patch(
            "modules.identity.infrastructure.repositories.invitations.send_mail",
            side_effect=OSError("smtp-secret"),
        ),
        patch(
            "modules.identity.infrastructure.repositories.invitations.revoke",
            side_effect=AuditUnavailableError(),
        ),
    ):
        with django_capture_on_commit_callbacks(execute=True):
            assert (
                client.post(
                    invitations(a),
                    {"email": "private@example.com", "role": "OPERATOR"},
                    format="json",
                ).status_code
                == 202
            )
    assert Invitation.objects.get().status == "PENDING"
    assert "invitation_compensation_unavailable" in caplog.text
    assert "private@example.com" not in caplog.text and "smtp-secret" not in caplog.text
    assert not AuditEvent.objects.filter(action="invitation.delivery_failed").exists()
