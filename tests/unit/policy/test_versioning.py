from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.policy.application.use_cases.change_policy_status import ChangePolicyStatus
from modules.policy.application.use_cases.create_policy_version import CreatePolicyVersion
from modules.policy.application.use_cases.get_policy_version import GetPolicyVersion
from modules.policy.application.use_cases.list_policy_versions import ListPolicyVersions
from modules.policy.application.use_cases.publish_policy_version import PublishPolicyVersion
from modules.policy.application.version_commands import CreateVersionCommand, VersionFilters
from modules.policy.domain.effective_version import effective_version
from modules.policy.domain.exceptions import (
    InvalidPolicyError,
    PolicyStateUnavailableError,
    PolicyVersionConflictError,
)
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyVersionStatus
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.policy.domain.version_lifecycle import next_version, publish
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError
from tests.unit.policy.helpers import terms

T = datetime(2026, 12, 1, tzinfo=UTC)


def history():
    policy = NegotiationPolicy(uuid4(), uuid4(), uuid4(), None, "ref", "Policy", True, T, T)
    draft = NegotiationPolicyVersion(
        uuid4(),
        policy.tenant_id,
        policy.id,
        1,
        PolicyVersionStatus.DRAFT,
        terms(),
        SelectionCriteria(),
        100,
        None,
        None,
        1,
        T,
    )
    return policy, draft


@pytest.mark.parametrize("value", [True, False, 1.0, "1", 0, -1, 2**31, None])
def test_expected_version_is_strict(value):
    with pytest.raises(InvalidPolicyError):
        CreateVersionCommand(value, terms(), SelectionCriteria(), 100)


def test_revision_numbers_and_limits():
    assert next_version(2, 2) == 3
    for latest, expected, code in [
        (2, 1, "version_conflict"),
        (2**31 - 1, 2**31 - 1, "version_limit_reached"),
    ]:
        with pytest.raises(PolicyVersionConflictError) as error:
            next_version(latest, expected)
        assert error.value.code == code


@pytest.mark.parametrize("scheduled", [False, True])
def test_publication_preserves_snapshot_and_actor(scheduled):
    _, draft = history()
    now = T + timedelta(days=1)
    if scheduled:
        draft = replace(draft, effective_from=now + timedelta(days=1))
    result = publish(draft, 1, now, None)
    assert result.status == PolicyVersionStatus.PUBLISHED
    assert result.published_at == now
    assert result.effective_from == (draft.effective_from if scheduled else now)
    assert result.created_by == draft.created_by
    assert result.terms is draft.terms and result.criteria is draft.criteria
    assert draft.status == PolicyVersionStatus.DRAFT
    assert publish(result, 9, now + timedelta(days=5), now) is result
    with pytest.raises(FrozenInstanceError):
        result.priority = 10


@pytest.mark.parametrize(
    "mode,code",
    [
        ("superseded", "draft_superseded"),
        ("past", "publication_retroactive"),
        ("end", "invalid_effective_interval"),
        ("order", "publication_order_conflict"),
        ("same", "publication_order_conflict"),
    ],
)
def test_publication_rejects_invalid_transition(mode, code):
    _, draft = history()
    now = T + timedelta(days=1)
    if mode == "past":
        draft = replace(draft, effective_from=T)
    if mode == "end":
        draft = replace(draft, effective_until=now)
    previous = now + timedelta(days=1) if mode == "order" else now if mode == "same" else None
    with pytest.raises(PolicyVersionConflictError) as error:
        publish(draft, 2 if mode == "superseded" else 1, now, previous)
    assert error.value.code == code


def test_inconsistent_clock_and_invalid_published_timestamps():
    _, draft = history()
    with pytest.raises(PolicyStateUnavailableError):
        publish(draft, 1, T - timedelta(seconds=1), None)
    with pytest.raises(InvalidPolicyError):
        replace(
            draft,
            status=PolicyVersionStatus.PUBLISHED,
            published_at=T + timedelta(days=1),
            effective_from=T,
        )


@pytest.mark.parametrize(
    "day,expected",
    [(-1, None), (0, 1), (13, 1), (14, 2), (18, 2), (19, None), (20, None), (24, None), (30, None)],
)
def test_temporal_boundaries_no_revival(day, expected):
    policy, draft = history()
    v1 = publish(draft, 1, T, None)
    v2 = publish(
        replace(
            draft,
            id=uuid4(),
            version=2,
            effective_from=T + timedelta(days=14),
            effective_until=T + timedelta(days=19),
        ),
        2,
        T,
        T,
    )
    v3 = replace(draft, id=uuid4(), version=3, effective_from=T + timedelta(days=24))
    result = effective_version(policy, [v3, v1, v2], T + timedelta(days=day))
    assert (result.version if result else None) == expected
    assert (
        effective_version(replace(policy, enabled=False), [v1, v2, v3], T + timedelta(days=day))
        is None
    )


def test_gaps_future_and_normalized_timezone():
    policy, draft = history()
    v1 = publish(replace(draft, effective_until=T + timedelta(days=1)), 1, T, None)
    v2 = publish(
        replace(draft, id=uuid4(), version=2, effective_from=T + timedelta(days=3)), 2, T, T
    )
    assert effective_version(policy, [v1, v2], T + timedelta(days=2)) is None
    assert effective_version(policy, [], T) is None
    assert effective_version(policy, [draft], T) is None
    local = datetime(2026, 11, 30, 21, tzinfo=timezone(timedelta(hours=-3)))
    assert effective_version(policy, [v1], local.astimezone(UTC)) == v1
    for invalid in (local, T.replace(tzinfo=None)):
        with pytest.raises(InvalidPolicyError):
            effective_version(policy, [v1], invalid)


@pytest.mark.parametrize(
    "mode",
    ["duplicate", "number", "foreign", "equal_start", "reversed_start", "creation", "publication"],
)
def test_reject_ambiguous_history(mode):
    policy, draft = history()
    v1 = publish(draft, 1, T, None)
    v2 = publish(
        replace(draft, id=uuid4(), version=2, effective_from=T + timedelta(days=2)), 2, T, T
    )
    if mode == "duplicate":
        v2 = replace(v2, id=v1.id)
    elif mode == "number":
        v2 = replace(v2, version=1)
    elif mode == "foreign":
        v2 = replace(v2, policy_id=uuid4())
    elif mode == "equal_start":
        v2 = replace(v2, effective_from=T)
    elif mode == "reversed_start":
        v1 = replace(v1, effective_from=T + timedelta(days=3))
    elif mode == "creation":
        v1 = replace(v1, created_at=T - timedelta(days=1))
    else:
        v1 = replace(v1, published_at=T + timedelta(days=1), effective_from=T + timedelta(days=1))
    with pytest.raises(PolicyStateUnavailableError):
        effective_version(policy, [v1, v2], T + timedelta(days=4))


@pytest.mark.parametrize(
    "cls,method,extra",
    [
        (CreatePolicyVersion, "create_version", "command"),
        (PublishPolicyVersion, "publish_version", "id"),
        (ChangePolicyStatus, "change_status", "bool"),
        (GetPolicyVersion, "get_version", "id"),
        (ListPolicyVersions, "list_versions", "filters"),
    ],
)
def test_use_cases_delegate_typed_arguments(cls, method, extra):
    policy, _ = history()
    context = TenantContext(policy.tenant_id, 1)
    repo = Mock()
    argument = {
        "command": CreateVersionCommand(1, terms(), SelectionCriteria(), 100),
        "id": uuid4(),
        "bool": False,
        "filters": VersionFilters(),
    }[extra]
    result = cls(repo).execute(context, policy.id, argument)
    args = (
        (context, policy.id, argument, 0, 20)
        if extra == "filters"
        else (context, policy.id, argument)
    )
    getattr(repo, method).assert_called_once_with(*args)
    assert result is getattr(repo, method).return_value
    with pytest.raises(TenantContextRequiredError):
        cls(repo).execute(None, policy.id, argument)
