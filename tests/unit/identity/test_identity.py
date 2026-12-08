from dataclasses import FrozenInstanceError, replace
from datetime import datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.identity.application.use_cases.authenticate_user import AuthenticateUser
from modules.identity.application.use_cases.bootstrap_manager import BootstrapManager
from modules.identity.application.use_cases.resolve_authenticated_context import (
    ResolveAuthenticatedContext,
)
from modules.identity.domain.entities import AuthenticatedIdentity, Membership
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.identity.domain.exceptions import (
    AccessDeniedError,
    InvalidCredentialsError,
    InvalidMembershipError,
    LoginLimitedError,
)
from modules.identity.domain.permissions import permits


@pytest.fixture
def membership():
    return Membership.create(1, uuid4(), MembershipRole.MANAGER)


def test_membership_defaults(membership):
    assert membership.is_active
    assert membership.created_at.utcoffset().total_seconds() == 0
    assert replace(membership, status=MembershipStatus.INACTIVE).is_active is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", "bad"),
        ("tenant_id", "bad"),
        ("user_id", 0),
        ("user_id", -1),
        ("user_id", True),
        ("user_id", "1"),
        ("role", "ADMIN"),
        ("status", "pending"),
        ("created_at", datetime(2026, 1, 1)),
        ("updated_at", datetime(2026, 1, 1)),
    ],
)
def test_membership_rejects_invalid(membership, field, value):
    with pytest.raises(InvalidMembershipError):
        replace(membership, **{field: value})


@pytest.mark.parametrize("field", ["id", "tenant_id", "user_id"])
def test_membership_immutable(membership, field):
    with pytest.raises(FrozenInstanceError):
        setattr(membership, field, None)


@pytest.mark.parametrize("role", ["MANAGER", "OPERATOR", "ADMIN", "", None])
@pytest.mark.parametrize(
    "action",
    [
        "creditor:list",
        "creditor:read",
        "creditor:create",
        "creditor:update",
        "membership:list",
        "membership:manage",
        "audit:read",
        "unknown",
    ],
)
def test_permission_matrix(role, action):
    expected = (role == "MANAGER" and action != "unknown") or (
        role == "OPERATOR" and action in {"creditor:list", "creditor:read"}
    )
    assert permits(role, action) is expected


def test_resolver_context(membership):
    repo = Mock()
    repo.get_active.return_value = membership
    context = ResolveAuthenticatedContext(repo).execute(
        1, str(membership.tenant_id), "creditor:create"
    )
    assert context.actor_id == 1
    assert context.tenant_id == membership.tenant_id


@pytest.mark.parametrize(
    "tenant,user", [("invalid", 1), (None, 1), ("", 1), (uuid4(), 0), (uuid4(), True)]
)
def test_resolver_rejects_before_query(tenant, user):
    repo = Mock()
    with pytest.raises(AccessDeniedError):
        ResolveAuthenticatedContext(repo).execute(user, tenant, "creditor:list")
    repo.get_active.assert_not_called()


@pytest.mark.parametrize(
    "case", ["absent", "inactive", "wrong_user", "wrong_tenant", "operator", "unknown"]
)
def test_resolver_denials(membership, case):
    repo = Mock()
    row = membership
    if case == "absent":
        row = None
    if case == "inactive":
        row = replace(row, status=MembershipStatus.INACTIVE)
    if case == "wrong_user":
        row = replace(row, user_id=2)
    if case == "wrong_tenant":
        row = replace(row, tenant_id=uuid4())
    if case == "operator":
        row = replace(row, role=MembershipRole.OPERATOR)
    repo.get_active.return_value = row
    with pytest.raises(AccessDeniedError):
        ResolveAuthenticatedContext(repo).execute(
            1, membership.tenant_id, "unknown" if case == "unknown" else "creditor:create"
        )


def test_distinct_roles(membership):
    repo = Mock()
    second = replace(membership, tenant_id=uuid4(), role=MembershipRole.OPERATOR)
    repo.get_active.side_effect = lambda uid, tid: (
        membership if tid == membership.tenant_id else second
    )
    resolver = ResolveAuthenticatedContext(repo)
    assert (
        resolver.execute(1, membership.tenant_id, "creditor:create").tenant_id
        == membership.tenant_id
    )
    with pytest.raises(AccessDeniedError):
        resolver.execute(1, second.tenant_id, "creditor:create")
    assert resolver.execute(1, second.tenant_id, "creditor:read").tenant_id == second.tenant_id


def test_authenticate_normalizes_only_limiter():
    auth, limiter = Mock(), Mock()
    auth.authenticate.return_value = AuthenticatedIdentity(1, "Alice")
    assert AuthenticateUser(auth, limiter).execute(" Alice ", "secret", "origin").user_id == 1
    limiter.consume.assert_called_once_with("alice", "origin")
    auth.authenticate.assert_called_once_with(" Alice ", "secret")


def test_limited_never_authenticates():
    auth, limiter = Mock(), Mock()
    limiter.consume.side_effect = LoginLimitedError(20)
    with pytest.raises(LoginLimitedError):
        AuthenticateUser(auth, limiter).execute("user", "secret", "origin")
    auth.authenticate.assert_not_called()


def test_invalid_credentials():
    auth = Mock()
    auth.authenticate.return_value = None
    with pytest.raises(InvalidCredentialsError):
        AuthenticateUser(auth, Mock()).execute("user", "secret", "origin")


def test_bootstrap_delegates(membership):
    repo = Mock()
    repo.bootstrap_manager.return_value = membership
    assert BootstrapManager(repo).execute("alfa", "user") == membership
