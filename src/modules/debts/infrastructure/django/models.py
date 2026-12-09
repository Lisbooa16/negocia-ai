from typing import ClassVar

from django.db import models
from django.db.models import F, Q


class Customer(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, db_index=False)
    full_name = models.CharField(max_length=255)
    cpf_fingerprint = models.CharField(max_length=64, editable=False)
    cpf_key_version = models.CharField(max_length=32, editable=False)
    created_at = models.DateTimeField(editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "created_at", "id"], name="customer_tenant_page_idx")
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "cpf_fingerprint"], name="customer_tenant_cpf_unique"
            ),
            models.CheckConstraint(
                condition=Q(cpf_fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="customer_valid_fingerprint",
            ),
            models.CheckConstraint(condition=~Q(full_name=""), name="customer_nonempty_name"),
            models.CheckConstraint(
                condition=Q(updated_at__gte=F("created_at")), name="customer_timestamp_order"
            ),
            models.CheckConstraint(
                condition=Q(cpf_key_version__regex=r"^[A-Za-z0-9_-]{1,32}$"),
                name="customer_valid_key_version",
            ),
        ]


class CustomerCPFKey(models.Model):
    """Singleton trust anchor, explicitly initialized; never stores the key."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    version = models.CharField(max_length=32)
    verifier = models.CharField(max_length=64)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(id=1), name="customer_key_singleton"),
            models.CheckConstraint(
                condition=Q(verifier__regex=r"^[0-9a-f]{64}$"), name="customer_key_verifier_shape"
            ),
        ]


class Portfolio(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey(
        "tenancy.Tenant", on_delete=models.PROTECT, db_index=False, editable=False
    )
    creditor = models.ForeignKey("tenancy.Creditor", on_delete=models.PROTECT, editable=False)
    external_reference = models.CharField(max_length=100, editable=False)
    name = models.CharField(max_length=255)
    status = models.CharField(
        max_length=8, choices=[("ACTIVE", "ACTIVE"), ("INACTIVE", "INACTIVE")], default="ACTIVE"
    )
    created_at = models.DateTimeField(editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "created_at", "id"], name="portfolio_tenant_page_idx"),
            models.Index(
                fields=["tenant", "creditor", "status"], name="portfolio_creditor_status_idx"
            ),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "creditor", "external_reference"],
                name="portfolio_reference_unique",
            ),
            models.UniqueConstraint(
                fields=["tenant", "creditor", "id"], name="portfolio_tenant_creditor_id_unique"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["ACTIVE", "INACTIVE"]), name="portfolio_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(name__regex=r"[^\s]"), name="portfolio_nonempty_name"
            ),
            models.CheckConstraint(
                condition=Q(external_reference__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$")
                & ~Q(external_reference__regex=r"[^a-z0-9._-]"),
                name="portfolio_valid_reference",
            ),
            models.CheckConstraint(
                condition=Q(updated_at__gte=F("created_at")), name="portfolio_timestamp_order"
            ),
        ]
