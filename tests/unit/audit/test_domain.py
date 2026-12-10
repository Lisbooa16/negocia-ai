from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.audit.application.query import AuditFilters, AuditPage, AuditPagination
from modules.audit.application.use_cases.list_audit_events import ListAuditEvents
from modules.audit.application.use_cases.record_audit_event import RecordAuditEvent
from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditOutcome, AuditReason
from modules.audit.domain.exceptions import AuditUnavailableError, AuditValidationError
from modules.audit.domain.metadata import AuditMetadata, AuditSource
from modules.tenancy.application.tenant_context import TenantContext


def event(**kwargs):
    return replace(
        AuditEvent(uuid4(), datetime.now(UTC), AuditAction.LOGIN, AuditOutcome.SUCCESS, uuid4()),
        actor_kind=None,  # Re-infer kind when this helper replaces the legacy actor fields.
        **kwargs,
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"id": "invalid"},
        {"correlation_id": None},
        {"tenant_id": "invalid"},
        {"occurred_at": datetime(2026, 1, 1)},
        {"occurred_at": datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=3)))},
        {"action": "auth.login"},
        {"outcome": "SUCCESS"},
        {"reason_code": "secret"},
        {"actor_id": 1},
        {"actor_verified": True},
        {"actor_id": True, "actor_verified": True},
        {"actor_id": -1, "actor_verified": True},
        {"actor_ref": "bad ref"},
        {"actor_ref": "x" * 101},
        {"actor_id": 1, "actor_verified": True, "actor_ref": "operator"},
        {"metadata": {}},
        {"reason_code": AuditReason.INVALID_CREDENTIALS},
        {"outcome": AuditOutcome.DENIED},
        {"action": AuditAction.ACCESS_DENIED},
        {"tenant_id": uuid4()},
        {"target_id": uuid4()},
        {"target_type": "TENANT"},
    ],
)
def test_invalid_event(kwargs):
    with pytest.raises(AuditValidationError):
        event(**kwargs)


@pytest.mark.parametrize(
    "kwargs", [{}, {"actor_ref": "operator-001"}, {"actor_id": 42, "actor_verified": True}]
)
def test_actor_and_immutability(kwargs):
    value = event(**kwargs)
    with pytest.raises(FrozenInstanceError):
        value.actor_id = 100
    with pytest.raises(FrozenInstanceError):
        value.metadata.source = AuditSource.CLI


@pytest.mark.parametrize(
    "field",
    [
        "password",
        "cpf",
        "token",
        "cookie",
        "email",
        "username",
        "ip",
        "headers",
        "body",
        "exception",
        "arbitrary",
    ],
)
def test_metadata_unknown(field):
    with pytest.raises(AuditValidationError):
        AuditMetadata.sanitize({field: "sensitive"})


@pytest.mark.parametrize("value", [None, 42, True, [], {}, "free text", "x" * 10000])
def test_metadata_invalid_source(value):
    with pytest.raises(AuditValidationError):
        AuditMetadata.sanitize({"source": value})


def test_metadata_input_cannot_mutate_event():
    data = {"source": "HTTP"}
    value = event(metadata=AuditMetadata.sanitize(data))
    data["source"] = "secret"
    assert value.metadata.as_dict() == {"source": "HTTP"}


@pytest.mark.parametrize(
    "kwargs", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": True}, {"limit": "20"}]
)
def test_pagination(kwargs):
    with pytest.raises(AuditValidationError):
        AuditPagination(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"action": "arbitrary"},
        {"outcome": "bad"},
        {"occurred_from": datetime(2026, 1, 1)},
        {
            "occurred_from": datetime(2026, 2, 1, tzinfo=UTC),
            "occurred_to": datetime(2026, 1, 1, tzinfo=UTC),
        },
    ],
)
def test_filters(kwargs):
    with pytest.raises(AuditValidationError):
        AuditFilters(**kwargs)


def test_record_preserves_event_and_failure():
    writer = Mock()
    value = event()
    RecordAuditEvent(writer).execute(value)
    writer.append.assert_called_once_with(value)
    writer.append.side_effect = AuditUnavailableError
    with pytest.raises(AuditUnavailableError):
        RecordAuditEvent(writer).execute(value)


def test_reader_context_and_typed_page():
    reader = Mock()
    context = TenantContext(uuid4(), 42)
    page = AuditPage((), 0, 20, 0)
    reader.list_page.return_value = page
    use_case = ListAuditEvents(reader)
    assert use_case.execute(context, AuditFilters(), AuditPagination()) == page
    from modules.tenancy.domain.exceptions import TenantContextRequiredError

    with pytest.raises(TenantContextRequiredError):
        use_case.execute(None, AuditFilters(), AuditPagination())
