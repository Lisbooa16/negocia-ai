from unittest.mock import Mock
from uuid import uuid4

import pytest

from modules.policy.application.ports.policy_repository import PolicyFilters, PolicyPage
from modules.policy.application.use_cases.create_policy import CreatePolicy
from modules.policy.application.use_cases.get_policy import GetPolicy
from modules.policy.application.use_cases.list_policies import ListPolicies
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy_version import PolicyAggregate
from modules.policy.domain.selection_criteria import SelectionCriteria
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import InvalidTenantContextError, TenantContextRequiredError
from tests.unit.policy.helpers import terms


def create(repo, context, **changes):
    data = dict(
        creditor_id=uuid4(),
        portfolio_id=None,
        external_reference="ref",
        name="Name",
        terms=terms(),
        criteria=SelectionCriteria(),
        priority=100,
    )
    return CreatePolicy(repo).execute(context, **(data | changes))


def test_create_builds_initial_draft_and_propagates_scope():
    repo = Mock()
    repo.create_with_initial_version.side_effect = lambda c, p, v: PolicyAggregate(p, v)
    context = TenantContext(uuid4(), 7)
    result = create(repo, context)
    assert result.policy.tenant_id == context.tenant_id
    assert result.latest_version.created_by == 7 and result.latest_version.version == 1
    assert repo.create_with_initial_version.call_args.args[0] is context
    repo.get_by_id.return_value = result
    assert GetPolicy(repo).execute(context, result.policy.id) is result
    page = PolicyPage((result,), 1, 0, 20)
    repo.list_page.return_value = page
    assert ListPolicies(repo).execute(context, PolicyFilters()) is page
    repo.list_page.assert_called_once_with(context, PolicyFilters(), 0, 20)


@pytest.mark.parametrize(
    "context,error", [(None, TenantContextRequiredError), (uuid4(), InvalidTenantContextError)]
)
def test_invalid_context_never_calls_port(context, error):
    repo = Mock()
    for op in (
        lambda: create(repo, context),
        lambda: GetPolicy(repo).execute(context, uuid4()),
        lambda: ListPolicies(repo).execute(context, PolicyFilters()),
    ):
        with pytest.raises(error):
            op()
    assert repo.mock_calls == []


@pytest.mark.parametrize(
    "offset,limit", [(-1, 20), (0, 0), (0, 101), (True, 1), (0, 1.0), (2**31, 1)]
)
def test_bad_page_never_calls_port(offset, limit):
    repo = Mock()
    with pytest.raises(InvalidPolicyError):
        ListPolicies(repo).execute(TenantContext(uuid4(), 1), PolicyFilters(), offset, limit)
    assert repo.mock_calls == []


def test_missing_actor_and_invalid_filters():
    with pytest.raises(InvalidPolicyError):
        create(Mock(), TenantContext(uuid4()))
    for changes in ({"enabled": 1}, {"creditor_id": "x"}, {"portfolio_id": False}):
        with pytest.raises(InvalidPolicyError):
            PolicyFilters(**changes)


def test_port_failures_propagate():
    repo = Mock()
    context = TenantContext(uuid4(), 1)
    for method, op in (
        ("create_with_initial_version", lambda: create(repo, context)),
        ("get_by_id", lambda: GetPolicy(repo).execute(context, uuid4())),
        ("list_page", lambda: ListPolicies(repo).execute(context, PolicyFilters())),
    ):
        getattr(repo, method).side_effect = RuntimeError("port unavailable")
        with pytest.raises(RuntimeError, match="port unavailable"):
            op()
