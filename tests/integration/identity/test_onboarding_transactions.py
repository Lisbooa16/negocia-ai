import secrets
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.mail import send_mail
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from modules.identity.infrastructure.django.models import Invitation
from modules.identity.infrastructure.repositories.invitations import DjangoInvitations, token_digest
from modules.identity.infrastructure.security.authorized_operation import authorized_operation

pytestmark = pytest.mark.django_db(transaction=True)


def test_real_commit_delivers_outside_business_transaction(world):
    a, _, users, _ = world
    observed = []

    def transport(*args, **kwargs):
        observed.append(connection.in_atomic_block)
        assert Invitation.objects.filter(email="new@example.com").exists()
        return send_mail(*args, **kwargs)

    with patch("modules.identity.infrastructure.repositories.invitations.send_mail", transport):
        with authorized_operation(
            users["ma"].pk, str(a.id), "membership:manage", write=True
        ) as context:
            DjangoInvitations().create(context, "new@example.com", "OPERATOR")
            assert not observed
    assert observed == [False]
    assert len(mail.outbox) == 1
    assert (
        token_digest(mail.outbox[0].body.splitlines()[-1]) == Invitation.objects.get().token_digest
    )


def test_real_rollback_drops_delivery_callback(world):
    a, _, users, _ = world
    with patch("modules.identity.infrastructure.repositories.invitations.send_mail") as transport:
        with pytest.raises(RuntimeError):
            with authorized_operation(
                users["ma"].pk, str(a.id), "membership:manage", write=True
            ) as context:
                DjangoInvitations().create(context, "new@example.com", "OPERATOR")
                raise RuntimeError()
    transport.assert_not_called()
    assert not Invitation.objects.exists()


def test_invitation_quota_network_call_precedes_business_locks(world, login_client):
    from modules.identity.infrastructure.security.invitation_rate_limiter import (
        RedisInvitationRateLimiter,
    )

    a, _, users, _ = world
    client = login_client(users["ma"])
    consume = RedisInvitationRateLimiter.issue
    observed = []

    def quota(self, *args):
        observed.append(connection.in_atomic_block)
        return consume(self, *args)

    with patch.object(RedisInvitationRateLimiter, "issue", quota):
        response = client.post(
            f"/api/v1/tenants/{a.id}/invitations/",
            {"email": "new@example.com", "role": "OPERATOR"},
            format="json",
        )
    assert response.status_code == 202
    assert observed == [False]


@pytest.mark.parametrize(
    "changes",
    [
        {"role": "ADMIN"},
        {"status": "EXPIRED"},
        {"token_digest": "secret"},
        {"email": "UPPER@example.com"},
        {"accepted_at": timezone.now()},
        {"status": "ACCEPTED"},
        {"status": "REVOKED"},
        {"expires_at": timezone.now() - timedelta(days=1)},
    ],
)
def test_invitation_database_constraints(world, changes):
    a, _, users, _ = world
    values = {
        "tenant_id": a.id,
        "invited_by": users["ma"],
        "email": "new@example.com",
        "role": "OPERATOR",
        "token_digest": token_digest(secrets.token_urlsafe(32)),
        "expires_at": timezone.now() + timedelta(days=1),
        **changes,
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        Invitation.objects.create(**values)
