from dataclasses import replace
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.policy.application.ports.policy_repository import PolicyFilters
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.infrastructure.repositories.django_policy_repository import (
    DjangoPolicyRepository,
)
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.domain.exceptions import TenantContextRequiredError, TenantScopeViolationError
from tests.unit.policy.test_policy_domain import policy, version

pytestmark = pytest.mark.django_db


def test_context_and_initial_state_guards_precede_database_queries():
    repo = DjangoPolicyRepository()
    root = policy()
    snapshot = version(root)
    with CaptureQueriesContext(connection) as queries:
        for context, error in [
            (None, TenantContextRequiredError),
            (TenantContext(root.tenant_id), InvalidPolicyError),
            (TenantContext(uuid4(), 1), TenantScopeViolationError),
            (TenantContext(root.tenant_id, 2), TenantScopeViolationError),
        ]:
            with pytest.raises(error):
                repo.create_with_initial_version(context, root, snapshot)
        context = TenantContext(root.tenant_id, 1)
        with pytest.raises(InvalidPolicyError):
            repo.create_with_initial_version(context, replace(root, enabled=False), snapshot)
        with pytest.raises(InvalidPolicyError):
            repo.create_with_initial_version(context, root, replace(snapshot, version=2))
        for operation in (
            lambda: repo.get_by_id(None, root.id),
            lambda: repo.list_page(None, PolicyFilters(), 0, 20),
        ):
            with pytest.raises(TenantContextRequiredError):
                operation()
    assert len(queries) == 0
