from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import DatabaseError, connection, transaction

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_id, correlation_scope
from modules.audit.infrastructure.django.models import AuditEvent
from modules.audit.infrastructure.service import record
from modules.consumer_access.application.context import ConsumerContext
from modules.debts.domain.exceptions import DebtNotFoundError
from modules.identity.domain.exceptions import AccessDeniedError
from modules.policy.application.use_cases.resolve_applicable_policy import ResolveApplicablePolicy
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError, TenantContextRequiredError
from modules.tenancy.infrastructure.django.models import Tenant

from .candidate_helpers import scenario
from .test_resolution import repository

pytestmark = pytest.mark.django_db


def assert_denial(reason, cid=None):
    event = AuditEvent.objects.get(action="access.denied")
    assert event.outcome == "DENIED" and event.reason_code == reason
    assert event.actor_kind == "ANONYMOUS" and not event.actor_verified
    assert event.actor_id is None and event.actor_ref is None
    assert event.tenant_id is None and event.target_type is None and event.target_id is None
    assert event.consumer_actor_id is None and event.consumer_session_id is None
    assert event.metadata == {"source": "INTERNAL"}
    if cid is not None:
        assert event.correlation_id == cid
    assert not AuditEvent.objects.filter(action="policy.resolve").exists()
    return event


@pytest.mark.parametrize("actor", ["external", "super", "mb", "inactive", "disabled"])
def test_unauthorized_actor_is_audited_without_claims(world, actor):
    s = scenario(world)
    cid = uuid4()
    context = TenantContext(s.tenant.id, s.users[actor].pk)
    with correlation_scope(cid), pytest.raises(AccessDeniedError):
        ResolveApplicablePolicy(repository()).execute(context, s.debt.id)
    assert_denial("MEMBERSHIP_DENIED", cid)


def test_suspended_tenant_is_audited(world):
    s = scenario(world)
    Tenant.objects.filter(pk=s.tenant.id).update(status="SUSPENDED")
    with pytest.raises(AccessDeniedError):
        ResolveApplicablePolicy(repository()).execute(s.context, s.debt.id)
    assert_denial("MEMBERSHIP_DENIED")


def test_role_denial_preserves_controlled_reason(world):
    s = scenario(world)
    with (
        patch(
            "modules.identity.application.use_cases.resolve_authenticated_context.permits",
            return_value=False,
        ),
        pytest.raises(AccessDeniedError) as error,
    ):
        ResolveApplicablePolicy(repository()).execute(s.context, s.debt.id)
    assert error.value.reason == "role"
    assert_denial("ROLE_DENIED")


def test_missing_and_external_debts_remain_indistinguishable(world):
    s, other = scenario(world), scenario(world, True)
    errors, events = [], []
    cid = uuid4()
    for debt_id in (uuid4(), other.debt.id):
        with correlation_scope(cid), pytest.raises(DebtNotFoundError) as error:
            ResolveApplicablePolicy(repository()).execute(s.context, debt_id)
        errors.append(error.value)
        events.append(assert_denial("RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE", cid))
        AuditEvent.objects.filter(action="access.denied").delete()
    assert type(errors[0]) is type(errors[1])
    assert str(errors[0]) == str(errors[1]) == "Debt not found"
    # Only event identity/time differ, never claims about the requested debt.
    fields = (
        "action",
        "outcome",
        "reason_code",
        "actor_kind",
        "actor_verified",
        "actor_id",
        "actor_ref",
        "tenant_id",
        "target_type",
        "target_id",
        "metadata",
        "correlation_id",
    )
    assert {f: getattr(events[0], f) for f in fields} == {f: getattr(events[1], f) for f in fields}


@pytest.mark.parametrize(
    "kind,error_type,reason",
    [
        ("actorless", AccessDeniedError, "MEMBERSHIP_DENIED"),
        ("none", TenantContextRequiredError, "INVALID_CONTEXT"),
        ("consumer", InvalidTenantContextError, "INVALID_CONTEXT"),
        ("malformed", InvalidTenantContextError, "INVALID_CONTEXT"),
    ],
)
def test_public_internal_entry_audits_invalid_context(world, kind, error_type, reason):
    s = scenario(world)
    contexts = {
        "actorless": TenantContext(s.tenant.id),
        "none": None,
        "consumer": object.__new__(ConsumerContext),
        "malformed": TenantContext(s.tenant.id, s.actor.pk),
    }
    object.__setattr__(contexts["malformed"], "tenant_id", "untrusted")
    with pytest.raises(error_type):
        ResolveApplicablePolicy(repository()).execute(contexts[kind], s.debt.id)
    assert_denial(reason)


@pytest.mark.parametrize(
    "original",
    [
        AccessDeniedError(),
        AccessDeniedError("role"),
        AccessDeniedError("uncontrolled"),
        DebtNotFoundError("Debt not found"),
        InvalidTenantContextError("Invalid context"),
    ],
)
@pytest.mark.parametrize(
    "failure",
    [
        AuditUnavailableError("audit unavailable"),
        DatabaseError("insert unavailable"),
        RuntimeError("writer failed"),
    ],
)
def test_secondary_audit_failure_preserves_original_exception(world, original, failure):
    s = scenario(world)
    repo = repository()
    with (
        patch.object(repo.candidates, "execute", side_effect=original),
        patch("modules.audit.infrastructure.service.DjangoAuditWriter.append", side_effect=failure),
        pytest.raises(type(original)) as error,
    ):
        ResolveApplicablePolicy(repo).execute(s.context, s.debt.id)
    assert error.value is original
    assert not AuditEvent.objects.filter(action__in=["access.denied", "policy.resolve"]).exists()


@pytest.mark.django_db(transaction=True)
def test_security_audit_runs_after_business_rollback(world):
    s = scenario(world)
    repo, cid = repository(), uuid4()
    original_name = Tenant.objects.get(pk=s.tenant.id).name
    original_error = DebtNotFoundError("Debt not found")
    observed = []

    def failing_selection(*args):
        assert connection.in_atomic_block
        Tenant.objects.filter(pk=s.tenant.id).update(name="uncommitted")
        raise original_error

    def audit(*args, **kwargs):
        assert not connection.in_atomic_block and not connection.needs_rollback
        assert Tenant.objects.get(pk=s.tenant.id).name == original_name
        observed.append(correlation_id())
        return record(*args, **kwargs)

    with (
        correlation_scope(cid),
        patch.object(repo.candidates, "execute", failing_selection),
        patch(
            "modules.policy.infrastructure.repositories.django_policy_resolution_repository.record",
            audit,
        ),
        pytest.raises(DebtNotFoundError) as error,
    ):
        ResolveApplicablePolicy(repo).execute(s.context, s.debt.id)
    assert error.value is original_error and observed == [cid]
    assert_denial("RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE", cid)


def test_broken_caller_transaction_skips_security_audit(world):
    s = scenario(world)
    original = AccessDeniedError()
    repo = repository()
    with transaction.atomic():
        transaction.set_rollback(True)
        with (
            patch(
                "modules.policy.infrastructure.repositories.django_policy_resolution_repository.authorized_operation",
                side_effect=original,
            ),
            patch(
                "modules.policy.infrastructure.repositories.django_policy_resolution_repository.record"
            ) as audit,
            pytest.raises(AccessDeniedError) as error,
        ):
            repo.resolve_for_debt(s.context, s.debt.id)
        assert error.value is original and connection.needs_rollback
        audit.assert_not_called()
    assert not AuditEvent.objects.filter(action="access.denied").exists()


def test_no_correlation_scope_establishes_one_id_for_denial(world):
    s = scenario(world)
    observed = []

    def deny(*args, **kwargs):
        observed.append(correlation_id())
        raise AccessDeniedError()

    with (
        patch(
            "modules.policy.infrastructure.repositories.django_policy_resolution_repository.authorized_operation",
            deny,
        ),
        pytest.raises(AccessDeniedError),
    ):
        repository().resolve_for_debt(s.context, s.debt.id)
    assert_denial("MEMBERSHIP_DENIED", observed[0])
