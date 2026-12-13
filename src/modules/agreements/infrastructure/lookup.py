from uuid import UUID

from django.db import DatabaseError, connection, transaction

from modules.agreements.domain.lifecycle import BLOCKING, AgreementStatus
from modules.agreements.infrastructure.django.models import Agreement
from modules.negotiation.application.eligibility import AgreementState


class DjangoActiveAgreementLookup:
    def lookup(self, tenant_id: UUID, debt_id: UUID) -> AgreementState:
        # Callers hold Tenant-first authorization locks. A missing local source,
        # invalid state or technical failure never means absence of an agreement.
        if not connection.in_atomic_block:
            return AgreementState.UNAVAILABLE
        try:
            with transaction.atomic():
                statuses = list(
                    Agreement.objects.filter(tenant_id=tenant_id, debt_id=debt_id).values_list(
                        "status", flat=True
                    )
                )
            for status in statuses:
                AgreementStatus(status)
            count = sum(s in BLOCKING for s in statuses)
            if count > 1:
                return AgreementState.UNAVAILABLE
            return AgreementState.ACTIVE if count else AgreementState.NONE
        except (DatabaseError, ValueError):
            return AgreementState.UNAVAILABLE
