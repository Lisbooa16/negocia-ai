from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from modules.negotiation.domain.session import NegotiationError, NegotiationSession, SessionStatus


@pytest.fixture
def session():
    now = datetime(2026, 12, 11, tzinfo=UTC)
    return NegotiationSession(
        uuid4(), uuid4(), uuid4(), uuid4(), SessionStatus.OPEN, 1, now, now, now + timedelta(days=7)
    )


def test_expiry_is_exclusive(session):
    assert not session.expired(session.expires_at - timedelta(microseconds=1))
    assert session.expired(session.expires_at)
    assert session.transition(SessionStatus.EXPIRED, 1, session.expires_at).version == 2
    with pytest.raises(NegotiationError, match="session_expired"):
        session.transition(SessionStatus.CLOSED, 1, session.expires_at)


@pytest.mark.parametrize(
    "target",
    [
        SessionStatus.OFFER_ACCEPTED,
        SessionStatus.AGREEMENT_CREATED,
        SessionStatus.COMPLETED,
        SessionStatus.NEGOTIATING,
        SessionStatus.EXPIRED,
    ],
)
def test_forbidden_transitions(session, target):
    with pytest.raises(NegotiationError, match="invalid_transition"):
        session.transition(target, 1, session.opened_at)


@pytest.mark.parametrize("expected", [0, 2, True, "1"])
def test_stale_and_untyped_versions(session, expected):
    with pytest.raises(NegotiationError, match="version_conflict"):
        session.transition(SessionStatus.CLOSED, expected, session.opened_at)


def test_terminal_cannot_reopen(session):
    closed = session.transition(SessionStatus.CLOSED, 1, session.opened_at)
    assert session.status == SessionStatus.OPEN
    with pytest.raises(NegotiationError, match="session_terminal"):
        closed.transition(SessionStatus.OPEN, 2, session.opened_at)


def test_clock_cannot_regress(session):
    with pytest.raises(NegotiationError, match="invalid_clock"):
        session.expired(session.opened_at - timedelta(microseconds=1))


@pytest.mark.parametrize(
    "origin",
    [
        SessionStatus.OPEN,
        SessionStatus.ELIGIBILITY_CHECKED,
        SessionStatus.OFFER_GENERATED,
        SessionStatus.NEGOTIATING,
    ],
)
@pytest.mark.parametrize("target", list(SessionStatus))
def test_complete_current_transition_matrix(session, origin, target):
    from dataclasses import replace

    from modules.negotiation.domain.session import TRANSITIONS

    current = replace(session, status=origin)
    if target == SessionStatus.CLOSED or target in TRANSITIONS[origin]:
        changed = current.transition(target, 1, current.opened_at)
        assert changed.version == 2 and changed.status == target
    else:
        with pytest.raises(NegotiationError, match="invalid_transition"):
            current.transition(target, 1, current.opened_at)
