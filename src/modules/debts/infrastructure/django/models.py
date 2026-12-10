from decimal import Decimal
from typing import ClassVar

from django.db import models
from django.db.models import F, Q

from modules.debts.domain.balance_version import BalanceReason, BalanceSource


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
            models.UniqueConstraint(fields=["tenant", "id"], name="customer_tenant_id_unique"),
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


class Contract(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey(
        "tenancy.Tenant", on_delete=models.PROTECT, db_index=False, editable=False
    )
    creditor = models.ForeignKey("tenancy.Creditor", on_delete=models.PROTECT, editable=False)
    customer = models.ForeignKey("debts.Customer", on_delete=models.PROTECT, editable=False)
    external_reference = models.CharField(max_length=100, editable=False)
    created_at = models.DateTimeField(editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "created_at", "id"], name="contract_tenant_page_idx"),
            models.Index(fields=["tenant", "customer"], name="contract_customer_idx"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "creditor", "external_reference"],
                name="contract_reference_unique",
            ),
            models.UniqueConstraint(
                fields=["tenant", "creditor", "id"], name="contract_tenant_creditor_id_uniq"
            ),
            models.CheckConstraint(
                condition=Q(external_reference__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$")
                & ~Q(external_reference__regex=r"[^a-z0-9._-]"),
                name="contract_valid_reference",
            ),
            models.CheckConstraint(
                condition=Q(updated_at__gte=F("created_at")), name="contract_timestamp_order"
            ),
        ]


class Debt(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey(
        "tenancy.Tenant", on_delete=models.PROTECT, db_index=False, editable=False
    )
    creditor = models.ForeignKey("tenancy.Creditor", on_delete=models.PROTECT, editable=False)
    contract = models.ForeignKey("debts.Contract", on_delete=models.PROTECT, editable=False)
    portfolio = models.ForeignKey("debts.Portfolio", on_delete=models.PROTECT, editable=False)
    original_amount = models.DecimalField(max_digits=18, decimal_places=2, editable=False)
    outstanding_amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, choices=[("BRL", "BRL")], editable=False)
    due_date = models.DateField()
    status = models.CharField(
        max_length=9, choices=[(s, s) for s in ["OPEN", "SETTLED", "CANCELLED"]]
    )
    balance_version = models.PositiveBigIntegerField()
    external_reference = models.CharField(max_length=100, editable=False)
    created_at = models.DateTimeField(editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "created_at", "id"], name="debt_tenant_page_idx"),
            models.Index(fields=["tenant", "contract"], name="debt_contract_idx"),
            models.Index(
                fields=["tenant", "portfolio", "status"], name="debt_portfolio_status_idx"
            ),
            models.Index(fields=["tenant", "status", "due_date"], name="debt_status_due_idx"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "creditor", "external_reference"], name="debt_reference_unique"
            ),
            models.UniqueConstraint(fields=["tenant", "id"], name="debt_tenant_id_unique"),
            models.CheckConstraint(
                condition=Q(
                    original_amount__gt=0, original_amount__lte=Decimal("9999999999999999.99")
                ),
                name="debt_original_finite",
            ),
            models.CheckConstraint(
                condition=Q(balance_version__gt=0), name="debt_positive_version"
            ),
            models.CheckConstraint(
                condition=Q(external_reference__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$")
                & ~Q(external_reference__regex=r"[^a-z0-9._-]"),
                name="debt_valid_reference",
            ),
            models.CheckConstraint(
                condition=Q(updated_at__gte=F("created_at")), name="debt_timestamp_order"
            ),
            models.CheckConstraint(
                condition=Q(
                    outstanding_amount__gte=0,
                    outstanding_amount__lte=Decimal("9999999999999999.99"),
                ),
                name="debt_balance_finite",
            ),
            models.CheckConstraint(condition=Q(currency="BRL"), name="debt_currency_valid"),
            models.CheckConstraint(
                condition=Q(status__in=["OPEN", "SETTLED", "CANCELLED"]), name="debt_status_valid"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="OPEN", outstanding_amount__gt=0)
                    | Q(status="SETTLED", outstanding_amount=0)
                    | ~Q(status__in=["OPEN", "SETTLED"])
                ),
                name="debt_status_balance",
            ),
        ]


class DebtBalanceVersion(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey(
        "tenancy.Tenant", on_delete=models.PROTECT, db_index=False, editable=False
    )
    debt = models.ForeignKey("debts.Debt", on_delete=models.PROTECT, editable=False)
    version = models.PositiveBigIntegerField()
    outstanding_amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, choices=[("BRL", "BRL")])
    status = models.CharField(
        max_length=9, choices=[(s, s) for s in ["OPEN", "SETTLED", "CANCELLED"]]
    )
    occurred_at = models.DateTimeField()
    source = models.CharField(max_length=24, choices=[(s.value, s.value) for s in BalanceSource])
    actor_id = models.PositiveBigIntegerField(null=True)
    external_update_reference = models.CharField(max_length=100, null=True)
    previous_outstanding_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    previous_status = models.CharField(max_length=9, null=True)
    reason_code = models.CharField(
        max_length=24, null=True, choices=[(r.value, r.value) for r in BalanceReason]
    )

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["debt", "version"], name="balance_debt_version_unique"),
            models.UniqueConstraint(
                fields=["debt", "external_update_reference"], name="balance_debt_reference_unique"
            ),
            models.CheckConstraint(
                condition=Q(reason_code__isnull=True)
                | Q(reason_code__in=[r.value for r in BalanceReason]),
                name="balance_reason_valid",
            ),
            models.CheckConstraint(
                condition=Q(previous_outstanding_amount__isnull=True)
                | Q(
                    previous_outstanding_amount__gte=0,
                    previous_outstanding_amount__lte=Decimal("9999999999999999.99"),
                ),
                name="balance_previous_finite",
            ),
            models.CheckConstraint(
                condition=Q(
                    version=1,
                    status="OPEN",
                    source="INITIAL_REGISTRATION",
                    previous_outstanding_amount__isnull=True,
                    previous_status__isnull=True,
                    reason_code__isnull=True,
                    external_update_reference__isnull=True,
                )
                | (
                    Q(
                        version__gt=1,
                        source__in=["MANUAL", "EXTERNAL"],
                        previous_outstanding_amount__isnull=False,
                        previous_outstanding_amount__gt=0,
                        previous_status__isnull=False,
                        previous_status="OPEN",
                        reason_code__isnull=False,
                        external_update_reference__isnull=False,
                        actor_id__isnull=False,
                    )
                ),
                name="balance_version_fields",
            ),
            models.CheckConstraint(
                condition=Q(version=1)
                | (
                    Q(reason_code__isnull=False)
                    & (
                        Q(
                            status="OPEN",
                            reason_code__in=["BALANCE_CORRECTION", "CREDITOR_BALANCE_UPDATE"],
                        )
                        | Q(status="SETTLED", reason_code="SETTLEMENT_CONFIRMED")
                        | Q(
                            status="CANCELLED",
                            reason_code__in=["CREDITOR_CANCELLATION", "INVALID_DEBT"],
                        )
                    )
                ),
                name="balance_reason_status",
            ),
            models.CheckConstraint(
                condition=Q(version=1)
                | ~Q(status="CANCELLED")
                | (
                    Q(previous_outstanding_amount__isnull=False)
                    & Q(outstanding_amount=F("previous_outstanding_amount"))
                ),
                name="balance_cancel_preserves",
            ),
            models.CheckConstraint(
                condition=Q(version=1)
                | ~Q(status="OPEN")
                | (
                    Q(previous_outstanding_amount__isnull=False)
                    & ~Q(outstanding_amount=F("previous_outstanding_amount"))
                ),
                name="balance_update_changes",
            ),
            models.CheckConstraint(condition=Q(version__gt=0), name="balance_positive_version"),
            models.CheckConstraint(
                condition=Q(actor_id__isnull=True) | Q(actor_id__gt=0),
                name="balance_positive_actor",
            ),
            models.CheckConstraint(
                condition=Q(source__in=[s.value for s in BalanceSource]),
                name="balance_source_valid",
            ),
            models.CheckConstraint(
                condition=Q(external_update_reference__isnull=True)
                | (
                    Q(external_update_reference__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$")
                    & ~Q(external_update_reference__regex=r"[^a-z0-9._-]")
                ),
                name="balance_reference_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    outstanding_amount__gte=0,
                    outstanding_amount__lte=Decimal("9999999999999999.99"),
                ),
                name="balance_balance_finite",
            ),
            models.CheckConstraint(condition=Q(currency="BRL"), name="balance_currency_valid"),
            models.CheckConstraint(
                condition=Q(status__in=["OPEN", "SETTLED", "CANCELLED"]),
                name="balance_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="OPEN", outstanding_amount__gt=0)
                    | Q(status="SETTLED", outstanding_amount=0)
                    | ~Q(status__in=["OPEN", "SETTLED"])
                ),
                name="balance_status_balance",
            ),
        ]


class ImportBatch(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.PROTECT)
    creditor = models.ForeignKey("tenancy.Creditor", on_delete=models.PROTECT)
    portfolio = models.ForeignKey("debts.Portfolio", on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=100, editable=False)
    content_fingerprint = models.CharField(max_length=64, editable=False)
    fingerprint_key_version = models.CharField(max_length=32, editable=False)
    schema_version = models.CharField(max_length=2, default="v1", editable=False)
    status = models.CharField(max_length=9, default="COMPLETED", editable=False)
    actor_id = models.PositiveBigIntegerField(editable=False)
    created_at = models.DateTimeField(editable=False)
    completed_at = models.DateTimeField(editable=False)
    total_rows = models.PositiveIntegerField(editable=False)
    customers_created = models.PositiveIntegerField(editable=False)
    customers_reused = models.PositiveIntegerField(editable=False)
    contracts_created = models.PositiveIntegerField(editable=False)
    contracts_reused = models.PositiveIntegerField(editable=False)
    debts_created = models.PositiveIntegerField(editable=False)
    debts_skipped = models.PositiveIntegerField(editable=False)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "portfolio", "idempotency_key"],
                name="import_portfolio_key_unique",
            ),
            models.CheckConstraint(
                condition=Q(content_fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="import_fingerprint_valid",
            ),
            models.CheckConstraint(
                condition=Q(fingerprint_key_version__regex=r"^[A-Za-z0-9_-]{1,32}$"),
                name="import_key_version_valid",
            ),
            models.CheckConstraint(
                condition=Q(idempotency_key__regex=r"^[a-z0-9][a-z0-9._-]{0,99}$"),
                name="import_idempotency_valid",
            ),
            models.CheckConstraint(
                condition=Q(schema_version="v1", status="COMPLETED"),
                name="import_schema_status_valid",
            ),
            models.CheckConstraint(condition=Q(actor_id__gt=0), name="import_actor_positive"),
            models.CheckConstraint(
                condition=Q(total_rows__gt=0)
                & Q(total_rows=F("debts_created") + F("debts_skipped")),
                name="import_debt_counts_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    customers_created__gte=0,
                    customers_reused__gte=0,
                    contracts_created__gte=0,
                    contracts_reused__gte=0,
                    debts_created__gte=0,
                    debts_skipped__gte=0,
                )
                & Q(total_rows__gte=F("customers_created") + F("customers_reused"))
                & Q(total_rows__gte=F("contracts_created") + F("contracts_reused"))
                & (Q(customers_created__gt=0) | Q(customers_reused__gt=0))
                & (Q(contracts_created__gt=0) | Q(contracts_reused__gt=0)),
                name="import_counts_valid",
            ),
            models.CheckConstraint(
                condition=Q(completed_at__gte=F("created_at")), name="import_timestamp_order"
            ),
        ]
