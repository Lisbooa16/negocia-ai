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
    user_id: int,
    tenant_id: str,
    action: str,
    *,
    write: bool,
    target_membership_id: str | None = None,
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
        # Resolve the target only inside the authorized tenant and under its lock.
        ids = [user_id]
        if target_membership_id is not None:
            target_user = (
                Membership.objects.filter(pk=target_membership_id, tenant_id=selected)
                .values_list("user_id", flat=True)
                .first()
            )
            if target_user is not None:
                ids.append(target_user)
        locked_users = list(User.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
        user = next((row for row in locked_users if row.pk == user_id), None)
        if user is None or not user.is_active:
            raise AccessDeniedError()
        list(
            Membership.objects.select_for_update()
            .filter(user_id__in=ids, tenant_id=selected)
            .order_by("pk")
        )
        yield resolver.execute(user_id, selected, action)
