from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from modules.audit.domain.entities import AuditEvent
from modules.audit.domain.enums import AuditAction, AuditOutcome, AuditReason, AuditTargetType
from modules.audit.domain.exceptions import AuditValidationError
from modules.audit.infrastructure.django.models import AuditEvent as Row
from modules.audit.infrastructure.repositories.events import DjangoAuditWriter, entity

pytestmark = pytest.mark.django_db


def event():
    return AuditEvent(
        uuid4(),
        datetime.now(UTC),
        AuditAction.POLICY_RESOLVE,
        AuditOutcome.SUCCESS,
        uuid4(),
        actor_id=1,
        actor_verified=True,
        tenant_id=uuid4(),
        target_type=AuditTargetType.POLICY_VERSION,
        target_id=uuid4(),
    )


@pytest.mark.parametrize(
    "changes,constraint",
    [
        ({"target_type": None, "target_id": None}, "audit_policy_resolution_identity"),
        ({"target_type": "DEBT"}, "audit_policy_resolution_identity"),
        ({"reason_code": "POLICY_CONFLICT"}, "audit_reason_presence"),
        ({"outcome": "DENIED", "target_type": "DEBT"}, "audit_reason_presence"),
        (
            {"outcome": "DENIED", "reason_code": "POLICY_CONFLICT"},
            "audit_policy_resolution_identity",
        ),
        ({"tenant_id": None}, "audit_policy_resolution_identity"),
        (
            {"actor_kind": "ANONYMOUS", "actor_id": None, "actor_verified": False},
            "audit_policy_resolution_identity",
        ),
        (
            {"action": "policy.create", "outcome": "DENIED", "reason_code": "POLICY_CONFLICT"},
            "audit_valid_result",
        ),
        (
            {"outcome": "DENIED", "target_type": "DEBT", "reason_code": "BUSINESS_RULE_VIOLATION"},
            "audit_valid_result",
        ),
        (
            {"outcome": "FAILURE", "reason_code": "PERSISTENCE_FAILURE"},
            "audit_policy_resolution_identity",
        ),
    ],
)
def test_catalog_constraints_enforced_by_postgresql(changes, constraint):
    if connection.vendor != "postgresql":
        pytest.skip("SQLSTATE and named constraints require PostgreSQL")
    original = event()
    kwargs = {
        name: getattr(original, name)
        for name in original.__dataclass_fields__
        if name != "metadata"
    }
    kwargs["metadata"] = original.metadata.as_dict()
    kwargs.update(changes)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        Row.objects.create(**kwargs)
    assert error.value.__cause__.sqlstate == "23514"
    assert error.value.__cause__.diag.constraint_name == constraint


@pytest.mark.parametrize(
    "changes",
    [
        {"target_type": None, "target_id": None},
        {"target_type": AuditTargetType.DEBT},
        {"reason_code": AuditReason.POLICY_CONFLICT},
        {"tenant_id": None},
        {"outcome": AuditOutcome.DENIED},
        {"outcome": AuditOutcome.FAILURE, "reason_code": AuditReason.PERSISTENCE_FAILURE},
    ],
)
def test_domain_rejects_invalid_resolution_audit(changes):
    with pytest.raises(AuditValidationError):
        replace(event(), **changes)


@pytest.mark.parametrize(
    "reason",
    [AuditReason.NO_APPLICABLE_POLICY, AuditReason.POLICY_CONFLICT, AuditReason.DEBT_NOT_ELIGIBLE],
)
def test_negative_results_roundtrip_existing_reader(reason):
    item = replace(
        event(), outcome=AuditOutcome.DENIED, reason_code=reason, target_type=AuditTargetType.DEBT
    )
    DjangoAuditWriter().append(item)
    assert entity(Row.objects.get(pk=item.id)) == item


@pytest.mark.django_db(transaction=True)
def test_catalog_upgrade_preserves_history_reverse_and_reapply():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate([("audit", "0013_remove_auditevent_audit_valid_result_and_more")])
        historical = replace(event(), action=AuditAction.POLICY_VERSION_PUBLISH)
        DjangoAuditWriter().append(historical)
        expected = list(Row.objects.values())
        MigrationExecutor(connection).migrate(leaves)
        assert list(Row.objects.values()) == expected
        MigrationExecutor(connection).migrate(
            [("audit", "0013_remove_auditevent_audit_valid_result_and_more")]
        )
        assert list(Row.objects.values()) == expected
        MigrationExecutor(connection).migrate(leaves)
        assert list(Row.objects.values()) == expected
        current = event()
        DjangoAuditWriter().append(current)
        assert entity(Row.objects.get(pk=current.id)) == current
    finally:
        MigrationExecutor(connection).migrate(leaves)
