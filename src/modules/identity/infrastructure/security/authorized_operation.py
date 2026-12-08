from collections.abc import Iterator
from contextlib import contextmanager

from django.db import transaction

from modules.identity.application.use_cases.resolve_authenticated_context import (
    ResolveAuthenticatedContext,
)
from modules.identity.domain.exceptions import AccessDeniedError
from modules.identity.infrastructure.django.models import Membership, User
from modules.identity.infrastructure.repositories.memberships import DjangoMembershipRepository
from modules.tenancy.application.tenant_context import TenantContext
from modules.tenancy.infrastructure.django.models import Tenant


@contextmanager
def authorized_operation(
    user_id: int, tenant_id: str, action: str, *, write: bool
) -> Iterator[TenantContext]:
    """Composition boundary: keep write authorization locks through business commit.

    Lock order is Tenant -> User -> Membership -> business resource. Future membership
    mutations must use the same order. No network calls belong inside this boundary.
    """
    resolver = ResolveAuthenticatedContext(DjangoMembershipRepository())
    preliminary = resolver.execute(user_id, tenant_id, action)
    if not write:
        yield preliminary
        return
    # Avoid locking another tenant for callers already known to lack access.
    # This check never substitutes for the authoritative revalidation under locks.
    selected = preliminary.tenant_id
    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().filter(pk=selected).first()
        if tenant is None or tenant.status != "ACTIVE":
            raise AccessDeniedError()
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if user is None or not user.is_active:
            raise AccessDeniedError()
        Membership.objects.select_for_update().filter(user_id=user_id, tenant_id=selected).first()
        yield resolver.execute(user_id, selected, action)
