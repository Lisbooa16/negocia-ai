from uuid import UUID

from django.db import DatabaseError, connection, transaction
from django.db.models import Count, Q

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
                counts = Agreement.objects.filter(tenant_id=tenant_id, debt_id=debt_id).aggregate(
                    blocking=Count("id", filter=Q(status__in=BLOCKING)),
                    invalid=Count(
                        "id", filter=Q(status__isnull=True) | ~Q(status__in=list(AgreementStatus))
                    ),
                )
            if counts["invalid"] or counts["blocking"] > 1:
                return AgreementState.UNAVAILABLE
            return AgreementState.ACTIVE if counts["blocking"] else AgreementState.NONE
        except DatabaseError:
            return AgreementState.UNAVAILABLE
