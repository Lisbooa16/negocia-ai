from django.utils import timezone

from modules.audit.domain.metadata import AuditMetadata
from modules.identity.infrastructure.django.models import Membership
from modules.identity.infrastructure.repositories.memberships import entity
from modules.identity.infrastructure.security.audit import security_event


class MembershipNotFoundError(Exception):
    pass


class DjangoMembershipManagement:
    """Mutations require authorized_operation's tenant, ordered user and membership locks."""

    def get(self, context, membership_id):
        row = (
            Membership.objects.select_related("user")
            .filter(tenant_id=context.tenant_id, pk=membership_id)
            .first()
        )
        if row is None:
            raise MembershipNotFoundError()
        return row

    def page(self, context, *, offset, limit, role=None, status=None):
        rows = Membership.objects.filter(tenant_id=context.tenant_id)
        if role:
            rows = rows.filter(role=role)
        if status:
            rows = rows.filter(status=status)
        count = rows.count()
        return list(
            rows.select_related("user").order_by("created_at", "id")[offset : offset + limit]
        ), count

    def update(self, context, membership_id, role, status):
        row = self.get(context, membership_id)
        previous = entity(row)
        others = (
            Membership.objects.filter(
                tenant_id=context.tenant_id,
                role="MANAGER",
                status="ACTIVE",
                user__is_active=True,
            )
            .exclude(pk=row.pk)
            .count()
        )
        updated = previous.change(
            role or previous.role,
            status or previous.status,
            user_active=row.user.is_active,
            other_managers=others,
            now=timezone.now(),
        )
        if updated == previous:
            return updated
        row.role, row.status, row.updated_at = updated.role, updated.status, updated.updated_at
        row.save(update_fields=["role", "status", "updated_at"])
        for field in ("role", "status"):
            if getattr(previous, field) != getattr(updated, field):
                security_event(
                    f"membership.change_{field}",
                    actor_id=context.actor_id,
                    tenant_id=context.tenant_id,
                    resource_id=row.id,
                    metadata=AuditMetadata.sanitize(
                        {
                            f"previous_{field}": getattr(previous, field),
                            f"new_{field}": getattr(updated, field),
                        }
                    ),
                )
        return updated
