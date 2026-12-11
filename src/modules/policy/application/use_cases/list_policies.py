from modules.policy.application.ports.policy_repository import (
    PolicyFilters,
    PolicyPage,
    PolicyRepository,
)
from modules.policy.domain.validation import MAX_INTEGER, integer
from modules.tenancy.application.tenant_context import TenantContext, require_context


def validate_page(offset: int, limit: int) -> None:
    integer(offset, 0, MAX_INTEGER)
    integer(limit, 1, 100)


class ListPolicies:
    def __init__(self, policies: PolicyRepository) -> None:
        self.policies = policies

    def execute(
        self,
        context: TenantContext,
        filters: PolicyFilters,
        offset: int = 0,
        limit: int = 20,
    ) -> PolicyPage:
        require_context(context)
        filters.__post_init__()
        validate_page(offset, limit)
        return self.policies.list_page(context, filters, offset, limit)
