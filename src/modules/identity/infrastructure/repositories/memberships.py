from uuid import UUID

from django.db import transaction

from modules.identity.domain.entities import Membership, MembershipSummary
from modules.identity.domain.enums import MembershipRole, MembershipStatus
from modules.identity.domain.exceptions import BootstrapConflictError
from modules.identity.infrastructure.django import models
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.infrastructure.django.models import Tenant


def entity(row: models.Membership) -> Membership:
    return Membership(
        row.id,
        row.user_id,
        row.tenant_id,
        MembershipRole(row.role),
        MembershipStatus(row.status),
        row.created_at,
        row.updated_at,
    )


class DjangoMembershipRepository:
    def get_active(self, user_id: int, tenant_id: UUID) -> Membership | None:
        row = models.Membership.objects.filter(
            user_id=user_id,
            tenant_id=tenant_id,
            user__is_active=True,
            status="ACTIVE",
            tenant__status="ACTIVE",
        ).first()
        return entity(row) if row else None

    def list_active(self, user_id: int) -> list[MembershipSummary]:
        return [
            MembershipSummary(row.tenant_id, row.tenant.name, MembershipRole(row.role))
            for row in models.Membership.objects.filter(
                user_id=user_id,
                user__is_active=True,
                status="ACTIVE",
                tenant__status="ACTIVE",
            )
            .select_related("tenant")
            .order_by("tenant__slug", "id")
        ]

    def bootstrap_manager(
        self, tenant_slug: str, username: str, actor_ref: str | None = None
    ) -> Membership:
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().filter(slug=tenant_slug).first()
            if tenant is None or tenant.status != "ACTIVE":
                raise BootstrapConflictError("An active tenant is required.")
            user = models.User.objects.select_for_update().filter(username=username).first()
            if user is None or not user.is_active:
                raise BootstrapConflictError("An existing active user is required.")
            current = (
                models.Membership.objects.select_for_update()
                .filter(
                    tenant=tenant,
                    user=user,
                )
                .first()
            )
            if current:
                if current.status == "ACTIVE" and current.role == "MANAGER":
                    return entity(current)
                raise BootstrapConflictError(
                    "Existing membership cannot be promoted or reactivated."
                )
            if models.Membership.objects.filter(
                tenant=tenant,
                role="MANAGER",
                status="ACTIVE",
                user__is_active=True,
            ).exists():
                raise BootstrapConflictError("Tenant already has an active manager.")
            membership = Membership.create(user.pk, tenant.id, MembershipRole.MANAGER)
            models.Membership.objects.create(
                id=membership.id,
                user=user,
                tenant=tenant,
                role=membership.role,
                status=membership.status,
                created_at=membership.created_at,
                updated_at=membership.updated_at,
            )
            security_event(
                "membership.bootstrap",
                tenant_id=tenant.id,
                resource_id=membership.id,
                actor_ref=actor_ref,
            )
            return membership
