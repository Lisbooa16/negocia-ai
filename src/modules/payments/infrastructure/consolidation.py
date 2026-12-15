"""Durable, local re-evaluation using persisted financial evidence only."""

from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

from django.db import transaction
from django.utils import timezone

from modules.agreements.domain.lifecycle import AgreementStatus
from modules.agreements.infrastructure.lifecycle import DjangoAgreementLifecycle
from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import audit, autocommit, emit, locked_agreement
from modules.payments.infrastructure.django.models import (
    PaymentAllocation,
    PaymentConsolidationWork,
    SettlementHold,
)
from modules.payments.infrastructure.overdue import consolidated
from modules.tenancy.infrastructure.django.models import Tenant


class DjangoPaymentConsolidation:
    def __init__(self, clock=None):
        self.clock = clock or timezone.now

    def request_locked(self, agreement):
        # Caller holds Tenant-first / Agreement locks. No callbacks or network.
        now = self.clock()
        row, _ = PaymentConsolidationWork.objects.update_or_create(
            tenant_id=agreement.tenant_id,
            agreement_id=agreement.id,
            defaults={
                "status": "PENDING",
                "requested_at": now,
                "next_attempt_at": now,
                "completed_at": None,
                "failure_code": "",
            },
        )
        return row

    def apply_locked(self, agreement, row, exclude_event_id=None):
        from modules.payments.infrastructure.reconciliation import PersistedPaymentAuthority

        allocation = (
            PaymentAllocation.objects.filter(
                tenant_id=agreement.tenant_id, agreement_id=agreement.id
            )
            .order_by("-created_at", "-id")
            .first()
        )
        if allocation is not None and agreement.status not in {"SETTLED", "BREACHED", "CANCELLED"}:
            try:
                target = consolidated(agreement, self.clock(), exclude_event_id)
            except PaymentError as error:
                row.status, row.failure_code = "PENDING", error.code
                row.next_attempt_at = self.clock() + timedelta(seconds=60)
                row.save()
                audit("payment.charge.recover", row.tenant_id, row.id)
                return "PENDING"
            if target.value != agreement.status:
                DjangoAgreementLifecycle(
                    PersistedPaymentAuthority(allocation.id, exclude_event_id), clock=self.clock
                ).transition(
                    agreement.tenant_id,
                    agreement.id,
                    target,
                    agreement.version,
                    uuid5(
                        NAMESPACE_URL,
                        f"payment-consolidation:{agreement.id}:{agreement.version}:{target.value}",
                    ),
                )
                agreement.refresh_from_db()
            if (
                target is AgreementStatus.SETTLED
                and not SettlementHold.objects.filter(
                    tenant_id=agreement.tenant_id, agreement_id=agreement.id
                ).exists()
            ):
                SettlementHold.objects.create(
                    tenant_id=agreement.tenant_id,
                    agreement_id=agreement.id,
                    debt_id=agreement.debt_id,
                    evidence_id=allocation.id,
                    balance_version=agreement.balance_version,
                    created_at=self.clock(),
                )
                emit(
                    agreement.tenant_id,
                    agreement.id,
                    "AgreementSettled",
                    allocation.id,
                    agreement.version,
                )
        row.status, row.completed_at, row.failure_code = "DONE", self.clock(), ""
        row.save()
        audit("payment.charge.recover", row.tenant_id, row.id)
        return "DONE"

    def recover(self, work_id):
        autocommit()
        preliminary = PaymentConsolidationWork.objects.get(id=work_id)
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(id=preliminary.tenant_id)
            agreement = locked_agreement(preliminary.tenant_id, preliminary.agreement_id)
            row = PaymentConsolidationWork.objects.select_for_update().get(id=work_id)
            if row.status == "DONE" or row.next_attempt_at > self.clock():
                return row.status
            if tenant.status != "ACTIVE":
                row.failure_code = "tenant_suspended"
                row.next_attempt_at = self.clock() + timedelta(seconds=60)
                row.save()
                audit("payment.charge.recover", row.tenant_id, row.id)
                return "PENDING"
            return self.apply_locked(agreement, row)
