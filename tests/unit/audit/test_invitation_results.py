import pytest

from modules.audit.domain.enums import AuditAction, AuditOutcome, AuditReason, valid_result


@pytest.mark.parametrize(
    "action,outcome,reason,expected",
    [
        ("invitation.create", "DENIED", "RATE_LIMITED", True),
        ("invitation.accept", "DENIED", "RATE_LIMITED", True),
        ("invitation.create", "FAILURE", "RATE_LIMITER_UNAVAILABLE", True),
        ("invitation.accept", "FAILURE", "RATE_LIMITER_UNAVAILABLE", True),
        ("invitation.delivery_failed", "FAILURE", "DELIVERY_UNAVAILABLE", True),
        ("invitation.accept", "FAILURE", "DELIVERY_UNAVAILABLE", False),
        ("auth.login", "FAILURE", "RATE_LIMITER_UNAVAILABLE", False),
        ("invitation.delivery_failed", "DENIED", "RATE_LIMITED", False),
        ("invitation.create", "DENIED", "RATE_LIMITER_UNAVAILABLE", False),
    ],
)
def test_invitation_result_catalog(action, outcome, reason, expected):
    assert valid_result(AuditAction(action), AuditOutcome(outcome), AuditReason(reason)) is expected
