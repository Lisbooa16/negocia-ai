"""Bounded SQL read model. Never joins monetary facts to their many-side children."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from modules.agreements.infrastructure.django.models import Agreement, AgreementEvent
from modules.debts.infrastructure.django.models import Debt
from modules.payments.infrastructure.django.models import (
    InstallmentPaymentState,
    PaymentAllocation,
    PaymentCharge,
    PaymentReconciliation,
    PaymentTransaction,
    SettlementHold,
)


def recovery(context, filters):
    zone = ZoneInfo(settings.BUSINESS_TIME_ZONE)
    start = datetime.combine(filters["date_from"], time.min, zone).astimezone(UTC)
    end = datetime.combine(filters["date_to"] + timedelta(days=1), time.min, zone).astimezone(UTC)
    tenant = context.tenant_id
    debts = Debt.objects.filter(tenant_id=tenant)
    for field in ("creditor_id", "portfolio_id"):
        if field in filters:
            debts = debts.filter(**{field: filters[field]})
    agreements = Agreement.objects.filter(tenant_id=tenant, debt_id__in=debts.values("id"))
    charges = PaymentCharge.objects.filter(
        tenant_id=tenant, agreement_id__in=agreements.values("id")
    )
    transactions = PaymentTransaction.objects.filter(tenant_id=tenant)
    # Uncorrelated financial facts belong to the tenant but cannot be attributed to a portfolio.
    if "creditor_id" in filters or "portfolio_id" in filters:
        transactions = transactions.filter(
            external_reference__in=charges.values("external_reference")
        )
    received = transactions.filter(confirmed_at__gte=start, confirmed_at__lt=end)
    allocations = PaymentAllocation.objects.filter(
        tenant_id=tenant,
        agreement_id__in=agreements.values("id"),
        created_at__gte=start,
        created_at__lt=end,
    )
    cohort = agreements.filter(created_at__gte=start, created_at__lt=end)
    reconciliations = PaymentReconciliation.objects.filter(
        tenant_id=tenant,
        status="DIVERGENT",
        created_at__gte=start,
        created_at__lt=end,
    )
    if "creditor_id" in filters or "portfolio_id" in filters:
        reconciliations = reconciliations.filter(charge_id__in=charges.values("id"))

    def cents(value):
        return format(Decimal(value or 0) / Decimal(100), ".2f")

    def total(query, field):
        return query.aggregate(value=Sum(field))["value"]

    series: dict[str, dict[str, str]] = {}
    for query, stamp, field, metric, is_cents in (
        (cohort, "created_at", "payable_total", "agreed", False),
        (received.filter(currency="BRL"), "confirmed_at", "amount_cents", "received", True),
        (allocations, "created_at", "amount_cents", "allocated", True),
    ):
        rows = (
            query.annotate(day=TruncDate(stamp, tzinfo=zone))
            .values("day")
            .annotate(value=Sum(field))
            .order_by("day")
        )
        for row in rows:
            day = row["day"].isoformat()
            series.setdefault(
                day, {"date": day, "agreed": "0.00", "received": "0.00", "allocated": "0.00"}
            )[metric] = cents(row["value"]) if is_cents else format(row["value"], ".2f")
    return {
        "metrics_version": 1,
        "as_of": timezone.now().isoformat(),
        "period": {
            "from": filters["date_from"].isoformat(),
            "to": filters["date_to"].isoformat(),
            "timezone": str(zone),
        },
        "currency": "BRL",
        "metrics": {
            "agreed_amount": format(total(cohort, "payable_total") or Decimal(0), ".2f"),
            "gross_received_amount": cents(total(received.filter(currency="BRL"), "amount_cents")),
            "gross_allocated_amount": cents(total(allocations, "amount_cents")),
            "agreements_created": cohort.count(),
            "current_settlement_holds": SettlementHold.objects.filter(
                tenant_id=tenant, agreement_id__in=agreements.values("id")
            ).count(),
            "current_overdue_installments": InstallmentPaymentState.objects.filter(
                tenant_id=tenant, agreement_id__in=agreements.values("id"), status="OVERDUE"
            ).count(),
            "agreements_settled_in_period": AgreementEvent.objects.filter(
                tenant_id=tenant,
                agreement_id__in=agreements.values("id"),
                state_after="SETTLED",
                occurred_at__gte=start,
                occurred_at__lt=end,
            )
            .values("agreement_id")
            .distinct()
            .count(),
        },
        "received_by_currency": [
            {"currency": row["currency"], "amount": cents(row["value"])}
            for row in received.values("currency")
            .annotate(value=Sum("amount_cents"))
            .order_by("currency")
        ],
        "current_agreement_states": list(
            agreements.values("status").annotate(count=Count("id")).order_by("status")
        ),
        "divergences": list(
            reconciliations.values("reason")
            .annotate(
                decisions=Count("id"), affected_transactions=Count("transaction_id", distinct=True)
            )
            .order_by("reason")
        ),
        "pending_correlation": (
            PaymentReconciliation.objects.filter(
                tenant_id=tenant,
                status="PENDING",
                reason="UNKNOWN_CHARGE",
                created_at__gte=start,
                created_at__lt=end,
            ).aggregate(
                decisions=Count("id"), affected_transactions=Count("transaction_id", distinct=True)
            )
            if "creditor_id" not in filters and "portfolio_id" not in filters
            else None
        ),
        "series": [series[day] for day in sorted(series)],
        "availability": {
            "net_recovery": "unavailable: reversal amount is not authoritative",
            "conversion_rate": "unavailable: cohort not approved",
            "recovery_rate": "unavailable: cohort not approved",
        },
    }
