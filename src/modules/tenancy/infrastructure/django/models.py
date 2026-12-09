from typing import ClassVar
from uuid import uuid4

from django.db import models
from django.db.models import Q

from modules.tenancy.domain.enums import CreditorStatus, TenantStatus


class Tenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True)
    status = models.CharField(
        max_length=9,
        default=TenantStatus.ACTIVE.value,
        choices=[(x.value, x.value) for x in TenantStatus],
    )
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=Q(status__in=[x.value for x in TenantStatus]),
                name="tenancy_tenant_status_valid",
            )
        ]


class Creditor(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, db_index=False)
    external_reference = models.CharField(max_length=100)
    legal_name = models.CharField(max_length=255)
    display_name = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=8,
        default=CreditorStatus.ACTIVE.value,
        choices=[(x.value, x.value) for x in CreditorStatus],
    )
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant", "id"], name="creditor_tenant_id_unique"),
            models.UniqueConstraint(
                fields=["tenant", "external_reference"], name="tenancy_creditor_reference_unique"
            ),
            models.CheckConstraint(
                condition=Q(status__in=[x.value for x in CreditorStatus]),
                name="tenancy_creditor_status_valid",
            ),
        ]
        indexes: ClassVar = [
            models.Index(fields=["tenant", "status"], name="tenancy_creditor_tenant_status")
        ]
