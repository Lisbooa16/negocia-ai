from typing import ClassVar
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from modules.identity.domain.invitations import InvalidInvitationError, normalize_email


class User(AbstractUser):
    """Global identity; tenant roles belong exclusively to Membership."""

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["email"], condition=~Q(email=""), name="identity_email_unique"
            ),
            models.CheckConstraint(
                condition=Q(email="")
                | Q(
                    email__regex=r"^[!-~]+$",
                    email=Lower(Trim("email")),
                ),
                name="identity_email_canonical",
            ),
        ]

    def save(self, *args, **kwargs):
        try:
            self.email = normalize_email(self.email) if self.email.strip() else ""
        except InvalidInvitationError as exc:
            raise ValidationError("Invalid email.") from exc
        return super().save(*args, **kwargs)


class Membership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_index=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, db_index=False)
    role = models.CharField(
        max_length=8, choices=[("MANAGER", "MANAGER"), ("OPERATOR", "OPERATOR")]
    )
    status = models.CharField(
        max_length=8, default="ACTIVE", choices=[("ACTIVE", "ACTIVE"), ("INACTIVE", "INACTIVE")]
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "user"], name="identity_membership_tenant_user"
            ),
            models.CheckConstraint(
                condition=Q(role__in=["MANAGER", "OPERATOR"]), name="identity_membership_role_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["ACTIVE", "INACTIVE"]),
                name="identity_membership_status_valid",
            ),
        ]
        indexes: ClassVar = [
            models.Index(fields=["user", "status"], name="identity_membership_usr_status"),
            models.Index(fields=["tenant", "status"], name="identity_membership_tnt_status"),
        ]


class Invitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT)
    email = models.EmailField(max_length=254)
    role = models.CharField(
        max_length=8, choices=[("MANAGER", "MANAGER"), ("OPERATOR", "OPERATOR")]
    )
    token_digest = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=8, default="PENDING")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="issued_invitations"
    )
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="accepted_invitations",
    )

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "email", "status"], name="identity_invitation_lookup")
        ]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(token_digest__regex=r"^[0-9a-f]{64}$"),
                name="identity_invitation_digest",
            ),
            models.CheckConstraint(
                condition=Q(email__regex=r"^[!-~]+$", email=Lower(Trim("email"))),
                name="identity_invitation_email",
            ),
            models.CheckConstraint(
                condition=Q(accepted_at__isnull=True)
                | Q(
                    accepted_at__gte=models.F("created_at"), accepted_at__lt=models.F("expires_at")
                ),
                name="identity_invitation_accepted_time",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True) | Q(revoked_at__gte=models.F("created_at")),
                name="identity_invitation_revoked_time",
            ),
            models.UniqueConstraint(
                fields=["tenant", "email"],
                condition=Q(status="PENDING"),
                name="identity_invitation_pending",
            ),
            models.CheckConstraint(
                condition=Q(role__in=["MANAGER", "OPERATOR"]), name="identity_invitation_role"
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=models.F("created_at")),
                name="identity_invitation_expiry",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="PENDING",
                        accepted_at__isnull=True,
                        accepted_by__isnull=True,
                        revoked_at__isnull=True,
                    )
                    | Q(
                        status="ACCEPTED",
                        accepted_at__isnull=False,
                        accepted_by__isnull=False,
                        revoked_at__isnull=True,
                    )
                    | Q(
                        status="REVOKED",
                        accepted_at__isnull=True,
                        accepted_by__isnull=True,
                        revoked_at__isnull=False,
                    )
                ),
                name="identity_invitation_state",
            ),
        ]
