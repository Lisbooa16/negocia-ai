from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from modules.identity.domain.entities import Membership
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.identity.domain.exceptions import InvalidMembershipError, LastManagerError
from modules.identity.domain.invitations import (
    InvalidInvitationError,
    Invitation,
    InvitationStatus,
    normalize_email,
)


def invitation():
    now = datetime.now(UTC)
    return Invitation(
        uuid4(),
        uuid4(),
        "person@example.com",
        MembershipRole.OPERATOR,
        "a" * 64,
        InvitationStatus.PENDING,
        now,
        now + timedelta(hours=24),
        1,
    )


@pytest.mark.parametrize(
    "value,expected",
    [
        (" Person@EXAMPLE.COM ", "person@example.com"),
        ("person+alias@example.com", "person+alias@example.com"),
        ("first.last@example.com", "first.last@example.com"),
    ],
)
def test_email_policy(value, expected):
    assert normalize_email(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "bad",
        "a@@example.com",
        "a..b@example.com",
        ".a@example.com",
        "á@example.com",
        "a@exämple.com",
        "a@foo..com",
        "a b@example.com",
    ],
)
def test_invalid_email(value):
    with pytest.raises(InvalidInvitationError):
        normalize_email(value)


def test_invitation_lifecycle_and_immutability():
    row = invitation()
    with pytest.raises(FrozenInstanceError):
        row.email = "other@example.com"
    accepted = row.accept(row.created_at + timedelta(minutes=1), 2)
    assert row.status == InvitationStatus.PENDING
    assert accepted.status == InvitationStatus.ACCEPTED
    for terminal in (accepted, row.revoke(row.created_at)):
        with pytest.raises(InvalidInvitationError):
            terminal.accept(row.created_at, 2)
        with pytest.raises(InvalidInvitationError):
            terminal.revoke(row.created_at)
    with pytest.raises(InvalidInvitationError):
        row.accept(row.expires_at, 2)


@pytest.mark.parametrize(
    "changes",
    [
        {"role": "ADMIN"},
        {"status": "EXPIRED"},
        {"token_digest": "token"},
        {"email": "UPPER@example.com"},
        {"accepted_at": datetime.now(UTC)},
        {"revoked_at": datetime.now(UTC)},
        {"expires_at": datetime.now()},
        {"tenant_id": "bad"},
        {"invited_by": 0},
        {"accepted_by": 0},
        {"accepted_by": 2},
        {"expires_at": datetime(2000, 1, 1, tzinfo=UTC)},
        {"created_at": datetime.now()},
        {
            "status": InvitationStatus.ACCEPTED,
            "accepted_by": 2,
            "accepted_at": datetime(2000, 1, 1, tzinfo=UTC),
        },
        {"status": InvitationStatus.REVOKED, "revoked_at": datetime(2000, 1, 1, tzinfo=UTC)},
    ],
)
def test_invalid_invitation_states(changes):
    with pytest.raises(InvalidInvitationError):
        replace(invitation(), **changes)


@pytest.mark.parametrize(
    "role,status",
    [
        (MembershipRole.OPERATOR, MembershipStatus.ACTIVE),
        (MembershipRole.MANAGER, MembershipStatus.INACTIVE),
        (MembershipRole.OPERATOR, MembershipStatus.INACTIVE),
    ],
)
def test_last_manager_and_state_change(role, status):
    row = Membership.create(1, uuid4(), MembershipRole.MANAGER)
    now = row.created_at + timedelta(seconds=1)
    with pytest.raises(LastManagerError):
        row.change(role, status, user_active=True, other_managers=0, now=now)
    updated = row.change(role, status, user_active=True, other_managers=1, now=now)
    assert (updated.id, updated.user_id, updated.tenant_id, updated.created_at) == (
        row.id,
        row.user_id,
        row.tenant_id,
        row.created_at,
    )
    assert updated.updated_at == now


def test_noop_and_disabled_identity():
    row = Membership.create(1, uuid4(), MembershipRole.MANAGER)
    assert (
        row.change(row.role, row.status, user_active=True, other_managers=0, now=datetime.now(UTC))
        is row
    )
    with pytest.raises(InvalidMembershipError):
        row.change(row.role, row.status, user_active=False, other_managers=1, now=datetime.now(UTC))


@pytest.mark.parametrize("role,status", [("ADMIN", "ACTIVE"), ("MANAGER", "UNKNOWN")])
def test_membership_rejects_unknown_catalogs(role, status):
    row = Membership.create(1, uuid4(), MembershipRole.MANAGER)
    with pytest.raises(InvalidMembershipError):
        row.change(role, status, user_active=True, other_managers=1, now=datetime.now(UTC))


@pytest.mark.parametrize(
    "data",
    [
        {"previous_role": "MANAGER"},
        {"previous_role": "MANAGER", "new_role": "ADMIN"},
        {"previous_status": "ACTIVE", "new_status": "BAD"},
        {"source": "HTTP", "email": "person@example.com"},
    ],
)
def test_audit_membership_metadata_rejects_unpaired_or_uncontrolled_values(data):
    from modules.audit.domain.exceptions import AuditValidationError
    from modules.audit.domain.metadata import AuditMetadata

    with pytest.raises(AuditValidationError):
        AuditMetadata.sanitize(data)
