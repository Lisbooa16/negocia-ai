"""Pure consumer domain and use-case checks; no services required."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditActorKind, AuditOutcome
from modules.audit.domain.exceptions import AuditValidationError
from modules.consumer_access.application.context import ConsumerContext, require_consumer
from modules.consumer_access.application.use_cases.access import (
    ExchangeGrant,
    GetConsumerDebt,
    IssueGrant,
    ListConsumerDebts,
    LogoutConsumer,
    ResolveConsumerContext,
    RevokeConsumerAccess,
)
from modules.consumer_access.domain.entities import (
    ConsumerAccessError,
    ConsumerGrant,
    ConsumerPrincipal,
    ConsumerSession,
    ConsumerVerification,
    GrantStatus,
    VerificationStatus,
)
from modules.consumer_access.infrastructure.security.credentials import (
    digest,
    generate_grant,
    generate_session,
)


def principal():
    return ConsumerPrincipal(*(uuid4() for _ in range(5)))


def verification():
    now = datetime.now(UTC)
    return ConsumerVerification(
        uuid4(), uuid4(), uuid4(), "provider", "opaque-evidence", now, now + timedelta(hours=1)
    )


def grant():
    now = datetime.now(UTC)
    return ConsumerGrant(
        uuid4(), uuid4(), uuid4(), uuid4(), "a" * 64, now, now + timedelta(minutes=10)
    )


def session():
    now = datetime.now(UTC)
    return ConsumerSession(
        uuid4(), uuid4(), uuid4(), uuid4(), uuid4(), "a" * 64, now, now + timedelta(minutes=30)
    )


@pytest.mark.parametrize(
    "field", ["tenant_id", "customer_id", "verification_id", "grant_id", "session_id"]
)
def test_principal_uuid_and_immutability(field):
    value = principal()
    with pytest.raises(ValueError):
        replace(value, **{field: str(uuid4())})
    with pytest.raises(FrozenInstanceError):
        value.customer_id = uuid4()
    for forbidden in ["username", "password", "is_staff", "is_superuser", "membership"]:
        assert not hasattr(value, forbidden)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "VERIFIED"},
        {"status": VerificationStatus.REVOKED},
        {"provider": "arbitrary@email"},
        {"evidence_reference": "personal data"},
        {"verified_at": datetime.now()},
        {"expires_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"verification_method": "EXTERNAL_IDENTITY"},
        {"tenant_id": "arbitrary"},
        {"revoked_at": datetime.now(UTC)},
    ],
)
def test_verification_validates(changes):
    with pytest.raises(ValueError):
        replace(verification(), **changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"token_digest": "g" * 64},
        {"status": "ISSUED"},
        {"status": GrantStatus.CONSUMED},
        {"status": GrantStatus.REVOKED},
        {"consumed_at": datetime.now(UTC)},
        {"revoked_at": datetime.now(UTC)},
        {"expires_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"issued_at": datetime.now()},
        {"customer_id": 1},
    ],
)
def test_grant_validates(changes):
    with pytest.raises(ValueError):
        replace(grant(), **changes)


def test_revocation_preserves_consumption():
    value = grant()
    consumed = replace(value, status=GrantStatus.CONSUMED, consumed_at=value.issued_at)
    revoked = replace(consumed, status=GrantStatus.REVOKED, revoked_at=consumed.issued_at)
    assert revoked.consumed_at == consumed.consumed_at
    assert "a" * 64 not in repr(revoked)
    assert "opaque-evidence" not in repr(verification())


@pytest.mark.parametrize(
    "changes",
    [
        {"session_digest": "invalid"},
        {"created_at": datetime.now()},
        {"expires_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"grant_id": None},
        {"revoked_at": datetime(2020, 1, 1, tzinfo=UTC)},
    ],
)
def test_session_validates(changes):
    with pytest.raises(ValueError):
        replace(session(), **changes)


def test_random_credentials_have_separate_formats_and_no_repr_leak():
    grants = {generate_grant() for _ in range(100)}
    sessions = {generate_session() for _ in range(100)}
    assert len(grants) == len(sessions) == 100
    for token in grants:
        assert len(token) == 47 and len(digest(token, "cg")) == 64
        with pytest.raises(ConsumerAccessError):
            digest(token, "cs")
    context = ConsumerContext(principal(), next(iter(sessions)))
    assert context.credential not in repr(context)
    require_consumer(context)
    with pytest.raises(ConsumerAccessError):
        require_consumer(context.principal)


@pytest.mark.parametrize(
    "credential",
    [None, "", str(uuid4()), "cg1_" + "a" * 42, "cg1_" + "a" * 44, "cg1_" + "a" * 43 + "\n", 123],
)
def test_credential_format_is_strict(credential):
    with pytest.raises(ConsumerAccessError):
        digest(credential, "cg")


@pytest.mark.parametrize(
    "offset,limit", [(-1, 20), (0, 0), (0, 101), (True, 1), (0, False), (0, "20")]
)
def test_pagination_rejects_before_adapter(offset, limit):
    reader = Mock()
    with pytest.raises(ConsumerAccessError):
        ListConsumerDebts(reader).execute(ConsumerContext(principal(), "secret"), offset, limit)
    reader.list_page.assert_not_called()


def test_issue_delivery_failure_revokes_without_returning_credential():
    verifier, delivery, store = Mock(), Mock(), Mock()
    verifier.verify.return_value = verification()
    delivery.deliver.side_effect = RuntimeError("provider-error")
    with pytest.raises(ConsumerAccessError) as error:
        IssueGrant(verifier, delivery, store, lambda: "transient-secret").execute("opaque")
    assert error.value.code == "delivery_unavailable"
    assert "transient-secret" not in str(error.value)
    store.cancel_delivery.assert_called_once_with("transient-secret")


def test_exchange_limits_before_lookup_and_simple_use_cases():
    store, limiter, reader, authority = Mock(), Mock(), Mock(), Mock()
    calls = Mock()
    calls.attach_mock(limiter, "limiter")
    calls.attach_mock(store, "store")
    ExchangeGrant(store, limiter).execute("token", "origin")
    assert [call[0] for call in calls.mock_calls] == ["limiter.consume", "store.exchange"]
    ResolveConsumerContext(store).execute("credential")
    store.resolve.assert_called_once_with("credential")
    LogoutConsumer(store).execute("credential")
    store.logout.assert_called_once_with("credential")
    context = ConsumerContext(principal(), "credential")
    GetConsumerDebt(reader).execute(context, uuid4())
    ListConsumerDebts(reader).execute(context)
    RevokeConsumerAccess(authority, store).execute(
        context.principal.tenant_id, context.principal.grant_id, "grant"
    )
    authority.authorize.assert_called_once()


@pytest.mark.parametrize(
    "changes",
    [
        {"actor_id": 1},
        {"actor_ref": "declared"},
        {"actor_verified": False},
        {"tenant_id": None},
        {"consumer_actor_id": None},
        {"consumer_session_id": None},
        {"actor_kind": AuditActorKind.STAFF},
        {"actor_kind": "CONSUMER"},
    ],
)
def test_typed_consumer_audit_rejects_mixed_or_unproven_actors(changes):
    event = AuditEvent(
        uuid4(),
        datetime.now(UTC),
        AuditAction.CONSUMER_DEBT_LIST,
        AuditOutcome.SUCCESS,
        uuid4(),
        actor_kind=AuditActorKind.CONSUMER,
        actor_verified=True,
        tenant_id=uuid4(),
        consumer_actor_id=uuid4(),
        consumer_session_id=uuid4(),
    )
    with pytest.raises(AuditValidationError):
        replace(event, **changes)
