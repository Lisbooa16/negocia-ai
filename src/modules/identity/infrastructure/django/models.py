from typing import ClassVar
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.utils import timezone


class User(AbstractUser):
    """Global identity; tenant roles belong exclusively to Membership."""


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
