import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from modules.audit.domain.exceptions import AuditUnavailableError
from modules.audit.infrastructure.correlation import correlation_id, correlation_scope
from modules.identity.domain.enums import MembershipRole
from modules.identity.domain.invitations import (
    InvalidInvitationError,
    InvitationStatus,
    normalize_email,
)
from modules.identity.domain.invitations import Invitation as InvitationEntity
from modules.identity.infrastructure.django.models import Invitation, Membership, User
from modules.identity.infrastructure.security.audit import security_event
from modules.tenancy.infrastructure.django.models import Tenant
from modules.tenancy.infrastructure.repositories.integrity import is_unique_violation

logger = logging.getLogger("negocia.identity")


def invitation_entity(row):
    return InvitationEntity(
        row.id,
        row.tenant_id,
        row.email,
        MembershipRole(row.role),
        row.token_digest,
        InvitationStatus(row.status),
        row.created_at,
        row.expires_at,
        row.invited_by_id,
        row.accepted_by_id,
        row.accepted_at,
        row.revoked_at,
    )


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def revoke(row, *, actor_id=None):
    if row.status != "PENDING":
        return
    updated = invitation_entity(row).revoke(timezone.now())
    row.status, row.revoked_at = updated.status, updated.revoked_at
    row.save(update_fields=["status", "revoked_at"])
    security_event(
        "invitation.revoke", actor_id=actor_id, tenant_id=row.tenant_id, resource_id=row.id
    )


def deliver(invitation_id, tenant_id, email, token, *, operation_id=None):
    """Called only after commit. Never log transport exceptions or email contents."""
    with correlation_scope(operation_id):
        _deliver(invitation_id, tenant_id, email, token)


def _deliver(invitation_id, tenant_id, email, token):
    try:
        delivered = send_mail(
            "Convite Negocia AI",
            f"Utilize o token no corpo do aceite em {settings.INVITATION_ACCEPT_URL}\n\n{token}",
            settings.DEFAULT_FROM_EMAIL,
            [email],
            fail_silently=False,
        )
        if delivered != 1:
            raise OSError("Delivery unavailable")
    except Exception:
        logger.error("invitation_delivery_unavailable invitation_id=%s", invitation_id)
        try:
            with transaction.atomic():
                Tenant.objects.select_for_update().get(pk=tenant_id)
                row = Invitation.objects.select_for_update().get(
                    pk=invitation_id, tenant_id=tenant_id
                )
                if row.status == "PENDING":
                    security_event(
                        "invitation.delivery_failed",
                        tenant_id=tenant_id,
                        resource_id=row.id,
                        result="delivery_unavailable",
                        mandatory=True,
                    )
                    revoke(row)
        except Exception:
            logger.error("invitation_compensation_unavailable invitation_id=%s", invitation_id)


class DjangoInvitations:
    def create(self, context, email, role):
        """Caller owns authorized_operation and the Tenant lock through commit."""
        email = normalize_email(email)
        for old in (
            Invitation.objects.select_for_update()
            .filter(tenant_id=context.tenant_id, email=email, status="PENDING")
            .order_by("pk")
        ):
            revoke(old, actor_id=context.actor_id)
        token = secrets.token_urlsafe(32)
        row = Invitation.objects.create(
            tenant_id=context.tenant_id,
            email=email,
            role=role,
            token_digest=token_digest(token),
            expires_at=timezone.now() + timedelta(seconds=settings.INVITATION_TTL_SECONDS),
            invited_by_id=context.actor_id,
        )
        invitation_entity(row)
        security_event(
            "invitation.create",
            actor_id=context.actor_id,
            tenant_id=context.tenant_id,
            resource_id=row.id,
        )
        operation_id = correlation_id()
        transaction.on_commit(
            lambda: deliver(row.id, row.tenant_id, email, token, operation_id=operation_id)
        )

    def accept(self, token, actor_id=None, username=None, password=None):
        digest = token_digest(token)
        selector = (
            Invitation.objects.filter(token_digest=digest)
            .values_list("tenant_id", flat=True)
            .first()
        )
        if selector is None:
            raise InvalidInvitationError()
        try:
            with transaction.atomic():
                tenant = Tenant.objects.select_for_update().get(pk=selector)
                if tenant.status != "ACTIVE":
                    raise InvalidInvitationError()
                # Invitation email is immutable. Its state is checked again after user locks.
                preliminary = Invitation.objects.get(token_digest=digest, tenant_id=selector)
                users = User.objects.select_for_update().filter(email=preliminary.email)
                if actor_id is not None:
                    users = User.objects.select_for_update().filter(pk=actor_id)
                user = users.order_by("pk").first()
                if actor_id is not None:
                    if (
                        user is None
                        or not user.is_active
                        or user.email != preliminary.email
                        or username is not None
                        or password is not None
                    ):
                        raise InvalidInvitationError()
                    list(
                        Membership.objects.select_for_update()
                        .filter(tenant_id=selector, user=user)
                        .order_by("pk")
                    )
                elif user is not None or username is None or password is None:
                    raise InvalidInvitationError()
                row = Invitation.objects.select_for_update().get(
                    token_digest=digest, tenant_id=selector
                )
                if row.status != "PENDING" or row.expires_at <= timezone.now():
                    raise InvalidInvitationError()
                if actor_id is None:
                    user = User(username=User.normalize_username(username), email=row.email)
                    user.full_clean(
                        exclude=["password"], validate_unique=False, validate_constraints=False
                    )
                    validate_password(password, user=user)
                    user.set_password(password)
                    user.save(force_insert=True)
                if (
                    user is None
                    or Membership.objects.filter(tenant_id=selector, user=user).exists()
                ):
                    raise InvalidInvitationError()
                membership = Membership.objects.create(tenant_id=selector, user=user, role=row.role)
                accepted = invitation_entity(row).accept(timezone.now(), user.pk)
                row.status, row.accepted_at = accepted.status, accepted.accepted_at
                row.accepted_by = user
                row.save(update_fields=["status", "accepted_at", "accepted_by"])
                security_event(
                    "invitation.accept", actor_id=actor_id, tenant_id=selector, resource_id=row.id
                )
                security_event(
                    "membership.create",
                    actor_id=actor_id,
                    tenant_id=selector,
                    resource_id=membership.id,
                )
        except IntegrityError as exc:
            expected = (
                ("identity_email_unique", "identity_user.email"),
                ("identity_user_username_key", "identity_user.username"),
                (
                    "identity_membership_tenant_user",
                    "identity_membership.tenant_id, identity_membership.user_id",
                ),
            )
            if not any(is_unique_violation(exc, name, columns) for name, columns in expected):
                raise
            raise InvalidInvitationError() from exc
        except ValidationError as exc:
            raise InvalidInvitationError() from exc
        except AuditUnavailableError:
            raise
