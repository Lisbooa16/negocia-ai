"""Restricted operational resumption of read-only financial discovery."""

import re
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from modules.payments.domain.contracts import PaymentError
from modules.payments.infrastructure.charges import audit, autocommit, emit
from modules.payments.infrastructure.django.models import PaymentQueryRecovery, PaymentQueryResume
from modules.tenancy.infrastructure.django.models import Tenant


def resume_query(
    tenant_id, charge_id, expected_generation, authorization_reference, operator_reference
):
    autocommit()
    if (
        type(expected_generation) is not int
        or expected_generation < 1
        or any(
            type(value) is not str or re.fullmatch(r"[A-Za-z0-9:/_.-]{1,160}", value) is None
            for value in (authorization_reference, operator_reference)
        )
    ):
        raise PaymentError("invalid_recovery_authorization", 400)
    with transaction.atomic():
        if Tenant.objects.select_for_update().filter(id=tenant_id).first() is None:
            raise PaymentError("recovery_not_exhausted_or_stale", 409)
        row = (
            PaymentQueryRecovery.objects.select_for_update()
            .filter(tenant_id=tenant_id, charge_id=charge_id)
            .first()
        )
        if row is None or row.generation != expected_generation or row.attempts != 8:
            raise PaymentError("recovery_not_exhausted_or_stale", 409)
        now = timezone.now()
        if row.lease_until is not None and row.lease_until > now:
            raise PaymentError("recovery_lease_active", 409)
        approval = PaymentQueryResume.objects.create(
            tenant_id=tenant_id,
            recovery_id=row.id,
            generation=row.generation + 1,
            authorization_reference=authorization_reference,
            operator_reference=operator_reference,
            created_at=now,
        )
        row.generation += 1
        row.attempts, row.attempt_id, row.lease_until = 0, uuid4(), None
        row.next_attempt_at, row.failure_code = now, ""
        row.save()
        audit("payment.charge.recover", tenant_id, charge_id)
        emit(tenant_id, row.id, "PaymentQueryResumed", approval.id, row.generation)
        return row.generation
