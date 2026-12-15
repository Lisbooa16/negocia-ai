from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from modules.agreements.domain.lifecycle import (
    AgreementStatus,
    TransitionEvidence,
    TransitionReason,
)
from modules.agreements.infrastructure.django.models import Agreement
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.payments.domain.contracts import PaymentError, TolerancePolicy
from modules.payments.infrastructure.charges import audit, autocommit, emit, locked_agreement
from modules.payments.infrastructure.django.models import (
    ApprovedTolerance,
    InstallmentPaymentState,
    PaymentEvent,
)
from modules.payments.infrastructure.integrity import (
    divergent_agreement,
    installment_blocked,
    pending_receipts,
)
from modules.tenancy.infrastructure.django.models import Tenant


def policy_for(agreement):
    row = ApprovedTolerance.objects.filter(
        tenant_id=agreement.tenant_id, agreement_id=agreement.id
    ).first()
    if row is None:
        raise PaymentError("tolerance_policy_unavailable")
    return TolerancePolicy(
        row.rule_id,
        row.rule_version,
        row.tenant_id,
        row.agreement_id,
        row.approved_by,
        row.effective_from,
        row.effective_until,
        row.grace_days,
        row.inclusive,
    )


def consolidated(agreement, now, exclude_event_id=None):
    states = InstallmentPaymentState.objects.filter(
        tenant_id=agreement.tenant_id, agreement_id=agreement.id
    )
    if not states.exists():
        raise PaymentError("payment_projection_unavailable")
    if divergent_agreement(agreement):
        raise PaymentError("financial_review_required", 409)
    if not states.exclude(status="PAID").exists():
        if pending_receipts(agreement, exclude_event_id=exclude_event_id):
            raise PaymentError("financial_review_required", 409)
        return AgreementStatus.SETTLED
    rule = policy_for(agreement)
    business_date = now.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date()
    # At most 25 immutable contractual obligations; no financial history materialized.
    overdue, ambiguous = False, False
    for state in states.exclude(status="PAID"):
        outcome = effective_overdue(agreement, state, rule, business_date, exclude_event_id)
        overdue = overdue or outcome == "OVERDUE"
        ambiguous = ambiguous or outcome == "RECONCILIATION_REQUIRED"
    if overdue:
        return AgreementStatus.OVERDUE
    if ambiguous or pending_receipts(agreement, exclude_event_id=exclude_event_id):
        raise PaymentError("financial_review_required", 409)
    if states.filter(status="PAID").exists():
        return AgreementStatus.ACTIVE
    return AgreementStatus.PENDING_PAYMENT


def effective_overdue(agreement, state, rule, business_date, exclude_event_id=None):
    if not rule.overdue(state.due_date, business_date):
        return "NOT_DUE"
    if installment_blocked(agreement, state.installment_id, exclude_event_id):
        return "RECONCILIATION_REQUIRED"
    return "OVERDUE"


class OverdueAuthority:
    def __init__(self, event_id):
        self.event_id = event_id

    def authorize(self, tenant_id, agreement_id):
        if not PaymentEvent.objects.filter(
            id=self.event_id,
            tenant_id=tenant_id,
            aggregate_id=agreement_id,
            event_type="InstallmentOverdue",
            rule_version__isnull=False,
        ).exists():
            raise PaymentError("overdue_evidence_unavailable")
        return self.event_id

    def evidence(self, tenant_id, agreement_id, expected, target, now):
        self.authorize(tenant_id, agreement_id)
        agreement = Agreement.objects.get(id=agreement_id, tenant_id=tenant_id)
        rule = policy_for(agreement)
        if target is not AgreementStatus.OVERDUE or consolidated(agreement, now) is not target:
            raise PaymentError("overdue_evidence_unavailable")
        return TransitionEvidence(
            tenant_id,
            agreement_id,
            expected,
            target,
            TransitionReason.OBLIGATION_OVERDUE,
            self.event_id,
            now,
            True,
            rule.version,
        )


class DjangoOverdue:
    def __init__(self, clock=None):
        self.clock = clock or timezone.now

    def process(self, state_id):
        autocommit()
        preliminary = InstallmentPaymentState.objects.get(id=state_id)
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            if tenant.status != "ACTIVE":
                return "TENANT_SUSPENDED"
            agreement = locked_agreement(tenant.id, preliminary.agreement_id)
            state = InstallmentPaymentState.objects.select_for_update().get(id=state_id)
            if (
                agreement.status in {"SETTLED", "BREACHED", "CANCELLED"}
                or state.status != "PENDING"
            ):
                return "INELIGIBLE"
            rule = policy_for(agreement)
            now = self.clock()
            day = now.astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date()
            outcome = effective_overdue(agreement, state, rule, day)
            if outcome != "OVERDUE":
                return outcome
            state.status, state.rule_version = "OVERDUE", rule.version
            state.version += 1
            state.updated_at = now
            state.save()
            event = emit(
                tenant.id,
                agreement.id,
                "InstallmentOverdue",
                state.installment_id,
                agreement.version + (agreement.status != "OVERDUE"),
                rule.version,
            )
            if agreement.status != "OVERDUE":
                DjangoAgreementLifecycle(OverdueAuthority(event.id), clock=self.clock).transition(
                    tenant.id, agreement.id, AgreementStatus.OVERDUE, agreement.version, event.id
                )
            audit("payment.installment.overdue", tenant.id, state.installment_id)
            return "OVERDUE"

    def batch(self, limit=100, cursor=None):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise PaymentError("invalid_batch_limit", 400)
        candidates = InstallmentPaymentState.objects.filter(
            status="PENDING",
            due_date__lte=self.clock().astimezone(ZoneInfo(settings.BUSINESS_TIME_ZONE)).date(),
        )
        if cursor:
            candidates = candidates.filter(id__gt=cursor)
        ids = list(candidates.order_by("id").values_list("id", flat=True)[:limit])
        counts: dict[str, int] = {}
        for state_id in ids:
            try:
                status = self.process(state_id)
            except PaymentError as error:
                status = error.code
            counts[status] = counts.get(status, 0) + 1
        return {"counts": counts, "cursor": str(ids[-1]) if ids else None}
