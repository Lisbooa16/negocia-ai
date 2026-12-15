"""Financial blockers shared by issuance, consolidation and the overdue worker."""

from django.db.models import Exists, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform

from modules.payments.infrastructure.django.models import (
    FinancialConfiguration,
    PaymentAllocation,
    PaymentCharge,
    PaymentReconciliation,
    PaymentWebhookEvent,
)


def pending_receipts(agreement, installment_id=None, exclude_event_id=None):
    charges = PaymentCharge.objects.filter(tenant_id=agreement.tenant_id, agreement_id=agreement.id)
    if installment_id is not None:
        charges = charges.filter(installment_id=installment_id)
    known = PaymentCharge.objects.filter(
        tenant_id=agreement.tenant_id,
        provider=OuterRef("provider"),
        account=OuterRef("account"),
        external_reference=OuterRef("scope_reference"),
    )
    accounts = FinancialConfiguration.objects.filter(
        tenant_id=agreement.tenant_id,
        creditor_id=agreement.creditor_id,
        provider=OuterRef("provider"),
        account=OuterRef("account"),
    )
    events = PaymentWebhookEvent.objects.filter(tenant_id=agreement.tenant_id).exclude(
        status="DONE"
    )
    if exclude_event_id is not None:
        events = events.exclude(id=exclude_event_id)
    # Known references block only their obligation/agreement. Uncorrelated receipts
    # conservatively block the receiving account's creditor, never unrelated accounts.
    return (
        events.annotate(
            scope_reference=KeyTextTransform("external_reference", "normalized"),
            scope_known=Exists(known),
            scope_account=Exists(accounts),
        )
        .filter(
            Q(scope_reference__in=charges.values("external_reference"))
            | Q(scope_known=False, scope_account=True)
        )
        .exists()
    )


def divergent_agreement(agreement):
    return PaymentReconciliation.objects.filter(
        tenant_id=agreement.tenant_id,
        charge_id__in=PaymentCharge.objects.filter(
            tenant_id=agreement.tenant_id, agreement_id=agreement.id
        ).values("id"),
        status="DIVERGENT",
    ).exists()


def installment_blocked(agreement, installment_id, exclude_event_id=None):
    charges = PaymentCharge.objects.filter(
        tenant_id=agreement.tenant_id, installment_id=installment_id
    )
    return (
        charges.filter(blocking=True).exists()
        or pending_receipts(agreement, installment_id, exclude_event_id)
        or PaymentAllocation.objects.filter(
            tenant_id=agreement.tenant_id, installment_id=installment_id
        ).exists()
        or PaymentReconciliation.objects.filter(
            tenant_id=agreement.tenant_id,
            charge_id__in=charges.values("id"),
            status__in=["DIVERGENT", "PENDING"],
        ).exists()
    )
