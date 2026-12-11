from decimal import Decimal
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from modules.shared.domain.decimals import MAX_AMOUNT


def bounded(field, minimum, maximum):
    return Q(**{f"{field}__gte": minimum, f"{field}__lte": maximum})


class NegotiationPolicy(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, db_index=False)
    creditor = models.ForeignKey("tenancy.Creditor", on_delete=models.PROTECT)
    portfolio = models.ForeignKey("debts.Portfolio", on_delete=models.PROTECT, null=True)
    external_reference = models.CharField(max_length=100, editable=False)
    name = models.CharField(max_length=255)
    enabled = models.BooleanField()
    created_at = models.DateTimeField(editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "created_at", "id"], name="policy_tenant_page_idx"),
            models.Index(fields=["tenant", "creditor", "portfolio"], name="policy_scope_idx"),
            models.Index(fields=["tenant", "enabled"], name="policy_enabled_idx"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "creditor", "external_reference"], name="policy_reference_unique"
            ),
            models.UniqueConstraint(fields=["tenant", "id"], name="policy_tenant_id_unique"),
            models.CheckConstraint(condition=Q(name__regex=r"[^\s]"), name="policy_nonempty_name"),
            models.CheckConstraint(
                condition=Q(external_reference__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$")
                & ~Q(external_reference__regex=r"[^a-z0-9._-]"),
                name="policy_valid_reference",
            ),
            models.CheckConstraint(
                condition=Q(updated_at__gte=F("created_at")), name="policy_timestamp_order"
            ),
        ]


class NegotiationPolicyVersion(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT, db_index=False)
    policy = models.ForeignKey(
        NegotiationPolicy, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    status = models.CharField(
        max_length=9, choices=[("DRAFT", "DRAFT"), ("PUBLISHED", "PUBLISHED")]
    )
    discount_min_pct = models.DecimalField(max_digits=4, decimal_places=2)
    discount_initial_pct = models.DecimalField(max_digits=4, decimal_places=2)
    discount_max_pct = models.DecimalField(max_digits=4, decimal_places=2)
    max_installments = models.IntegerField()
    min_installment_amount = models.DecimalField(max_digits=18, decimal_places=2)
    min_down_payment_pct = models.DecimalField(max_digits=4, decimal_places=2)
    first_payment_max_days = models.IntegerField()
    offer_expiry_hours = models.IntegerField()
    currency = models.CharField(max_length=3, choices=[("BRL", "BRL")])
    min_overdue_days = models.IntegerField(null=True)
    max_overdue_days = models.IntegerField(null=True)
    min_outstanding_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    max_outstanding_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    priority = models.IntegerField()
    effective_from = models.DateTimeField(null=True)
    effective_until = models.DateTimeField(null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(editable=False)
    published_at = models.DateTimeField(null=True)

    class Meta:
        indexes: ClassVar = [
            models.Index(
                fields=["tenant", "policy", "-effective_from"],
                condition=Q(status="PUBLISHED"),
                name="pv_published_start_idx",
            ),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["policy", "effective_from"],
                condition=Q(status="PUBLISHED"),
                name="pv_published_start_unique",
            ),
            models.UniqueConstraint(fields=["policy", "version"], name="policy_version_unique"),
            models.CheckConstraint(
                condition=bounded("version", 1, 2**31 - 1), name="pv_version_range"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["DRAFT", "PUBLISHED"]), name="pv_status_valid"
            ),
            *[
                models.CheckConstraint(
                    condition=bounded(field, 0, Decimal("99.99")), name=f"pv_{field}_range"
                )
                for field in (
                    "discount_min_pct",
                    "discount_initial_pct",
                    "discount_max_pct",
                    "min_down_payment_pct",
                )
            ],
            models.CheckConstraint(
                condition=Q(discount_min_pct__lte=F("discount_initial_pct"))
                & Q(discount_initial_pct__lte=F("discount_max_pct")),
                name="pv_discount_order",
            ),
            models.CheckConstraint(
                condition=bounded("max_installments", 1, 24), name="pv_installments_range"
            ),
            models.CheckConstraint(
                condition=bounded("min_installment_amount", Decimal("0.01"), MAX_AMOUNT),
                name="pv_installment_amount_range",
            ),
            models.CheckConstraint(
                condition=~Q(max_installments=1) | Q(min_down_payment_pct=0),
                name="pv_single_payment_entry",
            ),
            models.CheckConstraint(condition=Q(currency="BRL"), name="pv_currency_brl"),
            models.CheckConstraint(
                condition=bounded("first_payment_max_days", 0, 365), name="pv_first_payment_range"
            ),
            models.CheckConstraint(
                condition=bounded("offer_expiry_hours", 1, 168), name="pv_offer_expiry_range"
            ),
            *[
                models.CheckConstraint(
                    condition=Q(**{f"{field}__isnull": True}) | bounded(field, 0, 2**31 - 1),
                    name=f"pv_{field}_range",
                )
                for field in ("min_overdue_days", "max_overdue_days")
            ],
            *[
                models.CheckConstraint(
                    condition=Q(**{f"{field}__isnull": True})
                    | bounded(field, Decimal("0.01"), MAX_AMOUNT),
                    name=f"pv_{field}_range",
                )
                for field in ("min_outstanding_amount", "max_outstanding_amount")
            ],
            models.CheckConstraint(
                condition=Q(min_overdue_days__isnull=True)
                | Q(max_overdue_days__isnull=True)
                | Q(min_overdue_days__lte=F("max_overdue_days")),
                name="pv_overdue_order",
            ),
            models.CheckConstraint(
                condition=Q(min_outstanding_amount__isnull=True)
                | Q(max_outstanding_amount__isnull=True)
                | Q(min_outstanding_amount__lte=F("max_outstanding_amount")),
                name="pv_outstanding_order",
            ),
            models.CheckConstraint(
                condition=bounded("priority", 0, 1000), name="pv_priority_range"
            ),
            models.CheckConstraint(condition=Q(created_by__gt=0), name="pv_actor_positive"),
            models.CheckConstraint(
                condition=Q(effective_from__isnull=True)
                | Q(effective_until__isnull=True)
                | Q(effective_until__gt=F("effective_from")),
                name="pv_effective_order",
            ),
            models.CheckConstraint(
                condition=Q(status="DRAFT", published_at__isnull=True)
                | Q(
                    status="PUBLISHED",
                    published_at__isnull=False,
                    effective_from__isnull=False,
                    published_at__gte=F("created_at"),
                    effective_from__gte=F("published_at"),
                ),
                name="pv_publication_state",
            ),
        ]
