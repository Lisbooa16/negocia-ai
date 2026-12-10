import pytest

from modules.audit.domain.enums import AuditAction, AuditOutcome, AuditReason, valid_result


@pytest.mark.parametrize(
    "action",
    [
        AuditAction.CONSUMER_ACCESS_REQUEST,
        AuditAction.CONSUMER_GRANT_CONSUME,
        AuditAction.CONSUMER_DEBT_LIST,
        AuditAction.CONSUMER_DEBT_READ,
    ],
)
@pytest.mark.parametrize(
    "outcome,reason,expected",
    [
        (AuditOutcome.DENIED, AuditReason.CSRF_REJECTED, True),
        (AuditOutcome.DENIED, AuditReason.INVALID_CREDENTIALS, True),
        (AuditOutcome.DENIED, AuditReason.RATE_LIMITED, True),
        (AuditOutcome.DENIED, AuditReason.RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE, True),
        (AuditOutcome.FAILURE, AuditReason.RATE_LIMITER_UNAVAILABLE, True),
        (AuditOutcome.FAILURE, AuditReason.PERSISTENCE_FAILURE, True),
        (AuditOutcome.FAILURE, AuditReason.AUTHENTICATION_UNAVAILABLE, True),
        (AuditOutcome.DENIED, AuditReason.PERSISTENCE_FAILURE, False),
        (AuditOutcome.DENIED, AuditReason.RATE_LIMITER_UNAVAILABLE, False),
        (AuditOutcome.FAILURE, AuditReason.RATE_LIMITED, False),
        (AuditOutcome.SUCCESS, AuditReason.INVALID_CREDENTIALS, False),
    ],
)
def test_consumer_denials_are_distinct_from_operational_failures(action, outcome, reason, expected):
    assert valid_result(action, outcome, reason) is expected
